import json

from cdex.config import TaskConfig
from cdex.tasks import PlanStep, TaskManager, TaskPlan, TaskState, VerificationPlan


def plan(goal="修改两个文件"):
    return TaskPlan(
        goal=goal,
        files_to_change=["one.txt"],
        files_to_create=["two.txt"],
        steps=[PlanStep(order=1, description="修改 one.txt"), PlanStep(order=2, description="新增 two.txt")],
        verification=VerificationPlan(tests=["pytest"]),
        risks=["调用方可能受影响"],
        acceptance_criteria=["测试通过"],
    )


def test_plan_task_persists_transitions_and_plan(tmp_path):
    manager = TaskManager(tmp_path, "session-1")

    assert manager.start("修改两个文件")["status"] == "ok"
    assert manager.record.state is TaskState.PLANNING
    assert manager.save_plan(plan())["status"] == "ok"
    assert manager.confirm_plan()["status"] == "ok"
    assert manager.record.state is TaskState.EXECUTING

    task = json.loads((tmp_path / ".cdex/sessions/session-1/task.json").read_text(encoding="utf-8"))
    assert task["goal"] == "修改两个文件"
    assert task["active_edit_session"].startswith("edit_")
    assert (tmp_path / manager.record.plan_path).exists()
    assert len((tmp_path / ".cdex/sessions/session-1/task-history.jsonl").read_text().splitlines()) == 2


def test_invalid_transition_is_rejected(tmp_path):
    manager = TaskManager(tmp_path, "session-1")

    response = manager.transition(TaskState.COMPLETED)

    assert response["status"] == "failed"
    assert response["reason"] == "invalid_state_transition"


def test_verification_retry_loop_honors_limit(tmp_path):
    manager = TaskManager(tmp_path, "session-1", TaskConfig(retry_limit=2))
    manager.start("修改两个文件")
    manager.save_plan(plan())
    manager.confirm_plan()

    manager.mark_verifying()
    assert manager.verification_failed("tests_failed")["detail"]["to"] == "executing"
    manager.mark_verifying()
    assert manager.verification_failed("tests_failed")["detail"]["to"] == "failed"
    assert manager.record.retry_count == 2


def test_fast_path_still_writes_single_task_plan(tmp_path):
    manager = TaskManager(tmp_path, "session-1")

    manager.start("修改两个文件", fast_path=True)
    response = manager.begin_fast_path(plan())

    assert response["status"] == "ok"
    assert manager.record.state is TaskState.EXECUTING
    assert manager.load_plan().goal == "修改两个文件"


def test_recovery_required_after_reloading_unfinished_task(tmp_path):
    manager = TaskManager(tmp_path, "session-1")
    manager.start("修改两个文件", fast_path=True)

    restored = TaskManager(tmp_path, "session-1")

    assert restored.recovery_required() is True
    assert restored.record.goal == "修改两个文件"
