"""Web 客户端使用的异步审批队列。"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from cdex.approval import ApprovalEventSink, ApprovalOperation


@dataclass(slots=True)
class PendingApproval:
    id: str
    operation: ApprovalOperation
    decision: bool | None = None
    event: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "category": self.operation.category,
            "title": self.operation.title, "detail": self.operation.detail,
            "tool": self.operation.tool, "arguments": dict(self.operation.arguments),
            "decision": self.decision,
        }


class WebApprovalProvider:
    def __init__(self, *, timeout_seconds: float = 300) -> None:
        self.timeout_seconds = timeout_seconds
        self._pending: dict[str, PendingApproval] = {}
        self._lock = threading.RLock()
        self._event_sink: ApprovalEventSink | None = None
        self._approve_all = False

    def set_event_sink(self, sink: ApprovalEventSink | None) -> None:
        self._event_sink = sink

    def begin_request(self) -> None:
        with self._lock:
            self._approve_all = False

    def end_request(self) -> None:
        with self._lock:
            self._approve_all = False

    def request(self, operation: ApprovalOperation) -> bool:
        approval = PendingApproval(f"approval_{uuid4().hex}", operation)
        with self._lock:
            if self._approve_all:
                return True
            self._pending[approval.id] = approval
        if self._event_sink is not None:
            self._event_sink({"type": "approval_required", "approval": approval.public()})
        completed = approval.event.wait(self.timeout_seconds)
        with self._lock:
            self._pending.pop(approval.id, None)
        return completed and approval.decision is True

    def resolve(self, approval_id: str, approved: bool, approve_all: bool = False) -> bool:
        with self._lock:
            approval = self._pending.get(approval_id)
            if approval is None or approval.decision is not None:
                return False
            if approved and approve_all:
                self._approve_all = True
                approvals = tuple(self._pending.values())
            else:
                approvals = (approval,)
            for pending in approvals:
                if pending.decision is None:
                    pending.decision = approved
                    pending.event.set()
            return True

    def pending(self) -> list[dict[str, Any]]:
        with self._lock:
            return [approval.public() for approval in self._pending.values()]

    def close(self) -> None:
        with self._lock:
            approvals = tuple(self._pending.values())
        for approval in approvals:
            self.resolve(approval.id, False)
