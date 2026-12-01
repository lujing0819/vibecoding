"""定义提示词或任务子系统使用的不可变数据模型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


def utc_now() -> str:
    """实现 utc_now 对应的内部处理逻辑。"""
    return datetime.now(timezone.utc).isoformat()


class TaskState(StrEnum):
    """封装 TaskState 相关状态与操作。"""
    IDLE = "idle"
    PLANNING = "planning"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class PlanStep:
    """封装 PlanStep 相关状态与操作。"""
    order: int
    description: str
    depends_on: list[int] = field(default_factory=list)


@dataclass(slots=True)
class VerificationPlan:
    """封装 VerificationPlan 相关状态与操作。"""
    type_check: str = ""
    tests: list[str] = field(default_factory=list)
    lint: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TaskPlan:
    """封装 TaskPlan 相关状态与操作。"""
    goal: str
    files_to_change: list[str]
    steps: list[PlanStep]
    verification: VerificationPlan
    files_read_only: list[str] = field(default_factory=list)
    files_to_create: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """实现 to_dict 对应的内部处理逻辑。"""
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> TaskPlan:
        """实现 from_dict 对应的内部处理逻辑。"""
        return cls(
            goal=str(value["goal"]),
            files_to_change=[str(item) for item in value.get("files_to_change", [])],
            files_read_only=[str(item) for item in value.get("files_read_only", [])],
            files_to_create=[str(item) for item in value.get("files_to_create", [])],
            steps=[PlanStep(**item) for item in value.get("steps", [])],
            verification=VerificationPlan(**value.get("verification", {})),
            risks=[str(item) for item in value.get("risks", [])],
            acceptance_criteria=[str(item) for item in value.get("acceptance_criteria", [])],
        )


@dataclass(slots=True)
class TaskRecord:
    """封装 TaskRecord 相关状态与操作。"""
    task_id: str
    state: TaskState
    goal: str
    plan_path: str = ""
    active_edit_session: str = ""
    changed_files: list[str] = field(default_factory=list)
    retry_count: int = 0
    retry_limit: int = 3
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        """实现 to_dict 对应的内部处理逻辑。"""
        value = asdict(self)
        value["state"] = self.state.value
        return value

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> TaskRecord:
        """实现 from_dict 对应的内部处理逻辑。"""
        return cls(
            task_id=str(value["task_id"]),
            state=TaskState(value["state"]),
            goal=str(value.get("goal", "")),
            plan_path=str(value.get("plan_path", "")),
            active_edit_session=str(value.get("active_edit_session", "")),
            changed_files=[str(item) for item in value.get("changed_files", [])],
            retry_count=int(value.get("retry_count", 0)),
            retry_limit=int(value.get("retry_limit", 3)),
            created_at=str(value.get("created_at", utc_now())),
            updated_at=str(value.get("updated_at", utc_now())),
        )

