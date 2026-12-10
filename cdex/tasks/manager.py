"""管理任务状态机、计划持久化和验证重试状态。"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from cdex.config import TaskConfig
from cdex.tools.contracts import result

from .edit_session import EditSession, _atomic_json
from .models import TaskPlan, TaskRecord, TaskState, utc_now


ALLOWED_TRANSITIONS = {
    TaskState.IDLE: {TaskState.PLANNING, TaskState.EXECUTING},
    TaskState.PLANNING: {TaskState.EXECUTING, TaskState.CANCELLED, TaskState.INTERRUPTED},
    TaskState.EXECUTING: {TaskState.VERIFYING, TaskState.FAILED, TaskState.INTERRUPTED, TaskState.CANCELLED},
    TaskState.VERIFYING: {TaskState.EXECUTING, TaskState.COMPLETED, TaskState.FAILED, TaskState.INTERRUPTED, TaskState.CANCELLED},
    TaskState.COMPLETED: {TaskState.IDLE},
    TaskState.FAILED: {TaskState.IDLE, TaskState.CANCELLED},
    TaskState.INTERRUPTED: {TaskState.EXECUTING, TaskState.CANCELLED},
    TaskState.CANCELLED: {TaskState.IDLE},
}


class TaskManager:
    """封装 TaskManager 相关状态与操作。"""
    def __init__(
        self,
        project_root: str | Path,
        session_id: str,
        config: TaskConfig | None = None,
    ) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.project_root = Path(project_root).resolve()
        self.config = config or TaskConfig()
        self.session_dir = self.project_root / ".cdex" / "sessions" / session_id
        self.task_path = self.session_dir / "task.json"
        self.history_path = self.session_dir / "task-history.jsonl"
        self.record = self._load() or TaskRecord(task_id="", state=TaskState.IDLE, goal="")
        self.edit_session: EditSession | None = None

    def start(self, goal: str, *, fast_path: bool = False) -> dict:
        """启动流程并初始化所需状态。"""
        if self.record.state is not TaskState.IDLE:
            return result("failed", reason="task_already_active", detail={"state": self.record.state.value})
        task_id = f"task_{uuid4().hex}"
        self.record = TaskRecord(
            task_id=task_id,
            state=TaskState.IDLE,
            goal=goal,
            retry_limit=self.config.retry_limit,
        )
        target = TaskState.EXECUTING if fast_path and self.config.fast_path_enabled else TaskState.PLANNING
        return self.transition(target, reason="task_started")

    def save_plan(self, plan: TaskPlan) -> dict:
        """持久化当前数据和状态。"""
        if self.record.state is not TaskState.PLANNING:
            return result("failed", reason="invalid_task_state", detail={"state": self.record.state.value})
        if plan.goal != self.record.goal:
            return result("failed", reason="goal_mismatch")
        task_dir = self._task_dir()
        task_dir.mkdir(parents=True, exist_ok=True)
        _atomic_json(task_dir / "plan.json", plan.to_dict())
        (task_dir / "plan.md").write_text(_render_plan(plan), encoding="utf-8")
        self.record.plan_path = (task_dir / "plan.md").relative_to(self.project_root).as_posix()
        self._save()
        return result("ok", detail={"plan_path": self.record.plan_path})

    def confirm_plan(self) -> dict:
        """实现 confirm_plan 对应的内部处理逻辑。"""
        plan = self.load_plan()
        if plan is None:
            return result("failed", reason="plan_missing")
        transition = self.transition(TaskState.EXECUTING, reason="plan_confirmed")
        if transition["status"] != "ok":
            return transition
        files = [*plan.files_to_change, *plan.files_to_create]
        self.edit_session = EditSession(
            self.project_root,
            self._task_dir(),
            self.record.task_id,
            files,
            undo_stack_size=self.config.undo_stack_size,
        )
        self.record.active_edit_session = self.edit_session.session_id
        self._save()
        return result("ok", detail={"session_id": self.edit_session.session_id})

    def begin_fast_path(self, plan: TaskPlan) -> dict:
        """实现 begin_fast_path 对应的内部处理逻辑。"""
        if self.record.state is not TaskState.EXECUTING:
            return result("failed", reason="invalid_task_state")
        task_dir = self._task_dir()
        task_dir.mkdir(parents=True, exist_ok=True)
        _atomic_json(task_dir / "plan.json", plan.to_dict())
        (task_dir / "plan.md").write_text(_render_plan(plan), encoding="utf-8")
        self.record.plan_path = (task_dir / "plan.md").relative_to(self.project_root).as_posix()
        files = [*plan.files_to_change, *plan.files_to_create]
        self.edit_session = EditSession(self.project_root, task_dir, self.record.task_id, files)
        self.record.active_edit_session = self.edit_session.session_id
        self._save()
        return result("ok", detail={"session_id": self.edit_session.session_id})

    def register_file(self, path: str, *, creating: bool = False) -> dict:
        """执行中发现新文件时，将其加入计划和当前编辑事务。"""
        if self.record.state is not TaskState.EXECUTING or self.edit_session is None:
            return result("failed", reason="edit_session_missing")
        try:
            relative = self.edit_session._relative(path)
        except ValueError as error:
            return result("denied", reason="path_outside_project", detail={"error": str(error)})
        plan = self.load_plan()
        if plan is None:
            return result("failed", reason="plan_missing")
        if relative not in plan.files_to_change and relative not in plan.files_to_create:
            (plan.files_to_create if creating else plan.files_to_change).append(relative)
            _atomic_json(self._task_dir() / "plan.json", plan.to_dict())
            (self._task_dir() / "plan.md").write_text(_render_plan(plan), encoding="utf-8")
        self.edit_session.allowed_files.add(relative)
        return result("ok", detail={"path": relative})

    def mark_verifying(self) -> dict:
        """实现 mark_verifying 对应的内部处理逻辑。"""
        return self.transition(TaskState.VERIFYING, reason="edits_finished")

    def verification_failed(self, reason: str) -> dict:
        """实现 verification_failed 对应的内部处理逻辑。"""
        self.record.retry_count += 1
        self._save()
        if self.record.retry_count >= self.record.retry_limit:
            return self.transition(TaskState.FAILED, reason=reason)
        return self.transition(TaskState.EXECUTING, reason=reason)

    def complete(self, *, verified: bool = True) -> dict:
        """实现 complete 对应的内部处理逻辑。"""
        if self.edit_session is None:
            return result("failed", reason="edit_session_missing")
        committed = self.edit_session.commit()
        if committed["status"] != "ok":
            return committed
        transitioned = self.transition(
            TaskState.COMPLETED,
            reason="verification_passed" if verified else "agent_finished_unverified",
        )
        if transitioned["status"] == "ok":
            self.record.active_edit_session = ""
            self.record.changed_files = list(self.edit_session.entries)
            self._save()
        return transitioned

    def cancel(self, reason: str = "user_cancelled") -> dict:
        """实现 cancel 对应的内部处理逻辑。"""
        rollback = self.edit_session.rollback(reason) if self.edit_session is not None else result("ok")
        transitioned = self.transition(TaskState.CANCELLED, reason=reason)
        if transitioned["status"] == "ok":
            self.record.active_edit_session = ""
            self._save()
        return rollback if rollback["status"] != "ok" else transitioned

    def interrupt(self) -> dict:
        """实现 interrupt 对应的内部处理逻辑。"""
        return self.transition(TaskState.INTERRUPTED, reason="interrupted")

    def resume(self) -> dict:
        """实现 resume 对应的内部处理逻辑。"""
        if self.record.state is not TaskState.INTERRUPTED:
            return result("failed", reason="task_not_interrupted")
        return self.transition(TaskState.EXECUTING, reason="resumed")

    def transition(self, target: TaskState, *, reason: str = "") -> dict:
        """实现 transition 对应的内部处理逻辑。"""
        source = self.record.state
        if target not in ALLOWED_TRANSITIONS[source]:
            return result(
                "failed",
                reason="invalid_state_transition",
                detail={"from": source.value, "to": target.value},
            )
        self.record.state = target
        self.record.updated_at = utc_now()
        self._save()
        self.session_dir.mkdir(parents=True, exist_ok=True)
        with self.history_path.open("a", encoding="utf-8") as history:
            history.write(json.dumps({
                "task_id": self.record.task_id,
                "from": source.value,
                "to": target.value,
                "reason": reason,
                "at": self.record.updated_at,
            }, ensure_ascii=False) + "\n")
        return result("ok", detail={"from": source.value, "to": target.value})

    def load_plan(self) -> TaskPlan | None:
        """加载并返回所需数据。"""
        path = self._task_dir() / "plan.json"
        if not path.exists():
            return None
        return TaskPlan.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def recovery_required(self) -> bool:
        """实现 recovery_required 对应的内部处理逻辑。"""
        return self.record.state in {TaskState.EXECUTING, TaskState.VERIFYING, TaskState.INTERRUPTED}

    def _task_dir(self) -> Path:
        """实现 task_dir 对应的内部处理逻辑。"""
        return self.project_root / ".cdex" / "tasks" / self.record.task_id

    def _save(self) -> None:
        """持久化当前数据和状态。"""
        _atomic_json(self.task_path, self.record.to_dict())

    def _load(self) -> TaskRecord | None:
        """加载并返回所需数据。"""
        if not self.task_path.exists():
            return None
        return TaskRecord.from_dict(json.loads(self.task_path.read_text(encoding="utf-8")))


def _render_plan(plan: TaskPlan) -> str:
    """实现 render_plan 对应的内部处理逻辑。"""
    steps = "\n".join(f"{step.order}. {step.description}" for step in plan.steps) or "无"
    verification = [plan.verification.type_check, *plan.verification.tests, *plan.verification.lint]
    checks = "\n".join(f"- {command}" for command in verification if command) or "- 无"
    risks = "\n".join(f"- {risk}" for risk in plan.risks) or "- 无"
    criteria = "\n".join(f"- [ ] {item}" for item in plan.acceptance_criteria) or "- [ ] 完成计划步骤"
    return (
        f"# Task: {plan.goal}\n\n## 目标\n{plan.goal}\n\n"
        f"## 变更范围\n- files_to_change: {plan.files_to_change}\n"
        f"- files_read_only: {plan.files_read_only}\n- 预计新增: {plan.files_to_create}\n\n"
        f"## 执行步骤\n{steps}\n\n## 验证方式\n{checks}\n\n"
        f"## 风险与回滚\n{risks}\n- 回滚方式: edit_session rollback\n\n"
        f"## 验收标准\n{criteria}\n"
    )

