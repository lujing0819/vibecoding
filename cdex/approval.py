"""核心引擎使用的审批协议与操作数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


ApprovalEventSink = Callable[[dict[str, Any]], None]


@dataclass(frozen=True, slots=True)
class ApprovalOperation:
    category: str
    title: str
    detail: str
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)


class ApprovalProvider(Protocol):
    """由调用引擎的客户端实现具体审批交互。"""

    def set_event_sink(self, sink: ApprovalEventSink | None) -> None: ...
    def begin_request(self) -> None: ...
    def end_request(self) -> None: ...
    def request(self, operation: ApprovalOperation) -> bool: ...
    def close(self) -> None: ...


class DenyApprovalProvider:
    """无交互提供方：安全地拒绝所有需要批准的操作。"""

    def set_event_sink(self, sink: ApprovalEventSink | None) -> None:
        return

    def begin_request(self) -> None:
        return

    def end_request(self) -> None:
        return

    def request(self, operation: ApprovalOperation) -> bool:
        return False

    def close(self) -> None:
        return
