"""交互式接收问题，并按模型解析的间隔重复执行定时任务。"""

from __future__ import annotations

import argparse
import heapq
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field, StrictBool, StrictFloat, StrictInt, StrictStr

from cdex.config import load_config
from cdex.engine import AgentEngine, create_agent_engine, plan_command_task
from cdex.approval import ApprovalProvider
from cdex.model import create_chat_model
from cdex.safeguard import QueryRejected, SafeguardUnavailable, check_query


@dataclass(frozen=True)
class ScheduledTask:
    interval_seconds: float
    task: str


@dataclass(frozen=True)
class StopTask:
    pass


@dataclass(frozen=True)
class GoalTask:
    goal: str


@dataclass(frozen=True)
class PlanTask:
    task: str


class RequestClassification(BaseModel):
    scheduled: StrictBool = Field(description="是否为明确指定重复间隔的定时任务")
    goal_mode: StrictBool = Field(default=False, description="是否要求反复尝试直至目标达成")
    plan_mode: StrictBool = Field(default=False, description="是否明确要求使用计划模式执行任务")
    stop: StrictBool = Field(default=False, description="是否要求停止后台任务")
    interval_seconds: StrictInt | StrictFloat | None = Field(default=None, description="定时间隔，单位为秒")
    task: StrictStr | None = Field(default=None, description="去掉定时描述后的任务或目标文本")


def parse_request(question: str, model: Any) -> ScheduledTask | StopTask | GoalTask | PlanTask | None:
    parsed = model.with_structured_output(RequestClassification).invoke([
        ("system", "判断用户输入是定时任务、持续目标、计划模式、停止后台任务，还是普通请求。"
         "仅当重复间隔明确时 scheduled 才为 true。仅当用户明确要求反复尝试直至达成目标时 goal_mode 才为 true。"
         "仅当用户明确要求使用计划模式执行任务时 plan_mode 才为 true。"
         "仅当用户明确要求停止定时或目标任务时 stop 才为 true。最多将一个标记设为 true。"
         "将小时、分钟换算成秒；task 保留用户要执行的内容，去掉定时描述。"
         "不要执行任务，也不要猜测未给出的时间。"),
        ("human", question),
    ])
    if not isinstance(parsed, RequestClassification):
        raise ValueError("模型未返回有效的请求分类")
    if parsed.stop:
        return StopTask()
    if parsed.goal_mode:
        task = parsed.task
        if not isinstance(task, str) or not task.strip():
            raise ValueError("目标内容不能为空")
        return GoalTask(task.strip())
    if parsed.plan_mode:
        return PlanTask(question.strip())
    if not parsed.scheduled:
        return None
    interval = parsed.interval_seconds
    task = parsed.task
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not 1 <= interval <= 86400 * 365:
        raise ValueError("定时间隔必须为至少 1 秒的有效数字")
    if not isinstance(task, str) or not task.strip():
        raise ValueError("定时任务内容不能为空")
    return ScheduledTask(float(interval), task.strip())


class TaskLoop:
    def __init__(self, engine: Any, on_result: Callable[[ScheduledTask, str | None, Exception | None], None] | None = None) -> None:
        self.engine = engine
        self.on_result = on_result
        self._tasks: list[tuple[float, int, ScheduledTask]] = []
        self._next_id = 0
        self._condition = threading.Condition()
        self._engine_lock = threading.Lock()
        self._stopped = False
        self._stopped_event = threading.Event()
        self._worker = threading.Thread(target=self._run, name="cdex-task-loop", daemon=True)
        self._worker.start()

    def add(self, task: ScheduledTask) -> None:
        with self._condition:
            heapq.heappush(self._tasks, (time.monotonic() + task.interval_seconds, self._next_id, task))
            self._next_id += 1
            self._condition.notify()

    def invoke(self, question: str) -> str:
        with self._engine_lock:
            return self.engine.invoke(question)

    def close(self) -> None:
        self.stop()
        self._worker.join()

    def stop(self) -> None:
        """取消待执行任务并阻止正在运行的任务再次入队。"""
        with self._condition:
            self._stopped = True
            self._tasks.clear()
            self._stopped_event.set()
            self._condition.notify()

    def wait_until_stopped(self) -> None:
        self._stopped_event.wait()

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._stopped:
                    if not self._tasks:
                        self._condition.wait()
                        continue
                    deadline, task_id, task = self._tasks[0]
                    remaining = deadline - time.monotonic()
                    if remaining > 0:
                        self._condition.wait(remaining)
                        continue
                    heapq.heappop(self._tasks)
                    break
                if self._stopped:
                    return
            try:
                if isinstance(self.engine, AgentEngine):
                    answer = self.engine.invoke(task.task, trace_enabled=False)
                else:
                    answer = self.invoke(task.task)
                if self.on_result is not None:
                    self.on_result(task, answer, None)
                print(f"\n[定时任务] {task.task}\n{answer}", flush=True)
            except Exception as error:
                if self.on_result is not None:
                    self.on_result(task, None, error)
                print(f"\n[定时任务失败] {task.task}: {error}", flush=True)
            with self._condition:
                if not self._stopped:
                    heapq.heappush(self._tasks, (time.monotonic() + task.interval_seconds, task_id, task))
                    self._condition.notify()


_runtime: tuple[Any, TaskLoop] | None = None
_runtime_lock = threading.Lock()


def start_loop(
    project_root: str | Path | None = None,
    *,
    approval_provider: ApprovalProvider | None = None,
) -> None:
    """创建并保留模型与 Engine，供后续输入复用。"""
    global _runtime
    with _runtime_lock:
        if _runtime is not None:
            return
        settings = load_config(project_root or Path.cwd())
        model = create_chat_model(settings.model)
        engine = (
            create_agent_engine(config=settings, approval_provider=approval_provider)
            if approval_provider is not None
            else create_agent_engine(config=settings)
        )
        _runtime = (model, TaskLoop(engine))


def run_loop(question: str) -> str:
    """处理一条输入，并返回回答或定时任务确认信息。"""
    stripped = question.strip()
    if not stripped:
        return ""
    question = check_query(question if question == stripped else stripped)
    start_loop()
    assert _runtime is not None
    model, loop = _runtime
    if plan_command_task(question) is not None:
        return f"Agent> {loop.invoke(question)}"
    scheduled = parse_request(question, model)
    if isinstance(scheduled, StopTask):
        stop_loop()
        return "已停止定时任务。"
    if isinstance(scheduled, PlanTask):
        return f"Agent> {loop.invoke(f'/plan {scheduled.task}')}"
    if scheduled is None:
        return f"Agent> {loop.invoke(question)}"
    if isinstance(scheduled, ScheduledTask):
        scheduled = ScheduledTask(scheduled.interval_seconds, check_query(scheduled.task))
    loop.add(scheduled)
    print(f"已安排每 {scheduled.interval_seconds:g} 秒执行：{scheduled.task}", flush=True)
    try:
        loop.wait_until_stopped()
    finally:
        stop_loop()
    return ""


def stop_loop() -> None:
    """停止定时任务并释放 Engine。"""
    global _runtime
    with _runtime_lock:
        runtime = _runtime
        _runtime = None
    if runtime is not None:
        _, loop = runtime
        loop.close()
        loop.engine.close()


def main() -> None:
    from cdex.clients.cli_approval import CliApprovalProvider

    parser = argparse.ArgumentParser(description="cdex 定时任务交互循环")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Engine 工作区路径")
    args = parser.parse_args()
    try:
        question = input("你> ").strip()
        if question:
            question = check_query(question)
            start_loop(args.project, approval_provider=CliApprovalProvider())
            answer = run_loop(question)
            if answer:
                print(answer)
    except (EOFError, KeyboardInterrupt):
        print("\n已退出。")
    except (QueryRejected, SafeguardUnavailable) as error:
        print(error)
    except Exception as error:
        print(f"处理失败：{error}")
    finally:
        stop_loop()


if __name__ == "__main__":
    main()
