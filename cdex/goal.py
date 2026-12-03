"""在工作区会话中反复执行目标，并验证每轮 Agent 结果。"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from typing import Any

from pydantic import BaseModel, Field, model_validator


class GoalReview(BaseModel):
    passed: bool = Field(description="目标是否已完成")
    feedback: str = Field(description="未通过时需要改进的具体原因")

    @model_validator(mode="after")
    def require_feedback(self) -> GoalReview:
        if not self.passed and not self.feedback.strip():
            raise ValueError("未通过验证时必须给出改进原因")
        return self


def verify_result(goal: str, answer: str, review_agent: Callable[[str], GoalReview]) -> tuple[bool, str]:
    review_prompt = (
        "你是独立审核 Agent。请核查目标是否完成；如果目标或结果提到工作区文件，"
        "先读取相关文件并依据文件内容审核。文件工具的 / 是工作区根目录；"
        "主 Agent 命令中的 /shared/ 也是同一工作区的文件路径，审核时可直接读取对应文件。"
        "优先按目标中给出的文件名读取，不要根据主 Agent 的回答猜测文件位置。"
        "只进行审核，不修改文件、不运行命令、不代替主 Agent 执行任务。"
        "证据不足或文件无法读取时判定为未通过，并在反馈中说明尝试读取的路径及错误。"
        "请按审核结果的结构化字段返回 passed 和 feedback。"
        f"\n\n目标：{goal}\n\n主 Agent 结果：{answer}"
    )
    response = review_agent(review_prompt)
    if not isinstance(response, GoalReview):
        raise ValueError("审核 Agent 未返回有效的结构化结果")
    return response.passed, response.feedback.strip()


class GoalRunner:
    def __init__(
        self,
        goal: str,
        invoke_agent: Callable[[str], str],
        review_agent: Callable[[str], GoalReview],
        on_event: Callable[[dict[str, Any]], None],
        max_attempts: int = 5,
        stream_agent: Callable[[str], Iterator[str]] | None = None,
        on_complete: Callable[[], None] | None = None,
    ) -> None:
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("max_attempts 必须是大于零的整数")
        self.goal = goal
        self.max_attempts = max_attempts
        self._invoke_agent = invoke_agent
        self._stream_agent = stream_agent
        self._review_agent = review_agent
        self._on_event = on_event
        self._on_complete = on_complete
        self._stopped = threading.Event()
        self._worker = threading.Thread(target=self._run, name="cdex-goal", daemon=True)

    def start(self) -> None:
        self._worker.start()

    def stop(self) -> None:
        self._stopped.set()

    def close(self) -> None:
        self.stop()
        self._worker.join()

    def _run(self) -> None:
        try:
            feedback = ""
            attempt = 0
            while not self._stopped.is_set() and attempt < self.max_attempts:
                attempt += 1
                self._on_event({"type": "goal_attempt", "goal": self.goal, "attempt": attempt,
                                "max_attempts": self.max_attempts})
                self._on_event({"type": "goal_phase", "goal": self.goal, "attempt": attempt,
                                "phase": "running"})
                prompt = self.goal if not feedback else (
                    f"继续完成目标：{self.goal}\n上一轮验证未通过，原因：{feedback}\n请根据反馈修正并给出可验证的结果。"
                )
                if self._stream_agent is None:
                    answer = self._invoke_agent(prompt)
                else:
                    answer = ""
                    for output in self._stream_agent(prompt):
                        if self._stopped.is_set():
                            break
                        if output:
                            answer = output
                            self._on_event({"type": "goal_progress", "goal": self.goal,
                                            "attempt": attempt, "text": output[:100]})
                if self._stopped.is_set():
                    break
                self._on_event({"type": "goal_phase", "goal": self.goal, "attempt": attempt,
                                "phase": "reviewing"})
                passed, feedback = verify_result(self.goal, answer, self._review_agent)
                if self._stopped.is_set():
                    break
                exhausted = not passed and attempt == self.max_attempts
                self._on_event({"type": "goal_result", "goal": self.goal, "attempt": attempt,
                                "answer": answer, "passed": passed, "feedback": feedback,
                                "exhausted": exhausted})
                if passed:
                    self._on_event({"type": "goal_finished", "goal": self.goal, "attempt": attempt,
                                    "status": "passed"})
                    break
                if exhausted:
                    self._on_event({"type": "goal_finished", "goal": self.goal, "attempt": attempt,
                                    "status": "exhausted"})
        except Exception as error:
            if not self._stopped.is_set():
                self._on_event({"type": "goal_error", "goal": self.goal, "error": str(error)})
                self._on_event({"type": "goal_finished", "goal": self.goal,
                                "attempt": attempt, "status": "error"})
        finally:
            if self._on_complete is not None:
                self._on_complete()
