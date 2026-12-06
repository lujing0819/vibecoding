"""命令行客户端使用的同步终端审批。"""

from __future__ import annotations

from collections.abc import Callable

from cdex.approval import ApprovalEventSink, ApprovalOperation


class CliApprovalProvider:
    def __init__(self, input_reader: Callable[[str], str] = input) -> None:
        self._input_reader = input_reader
        self._approve_all = False

    def set_event_sink(self, sink: ApprovalEventSink | None) -> None:
        return

    def begin_request(self) -> None:
        self._approve_all = False

    def end_request(self) -> None:
        self._approve_all = False

    def request(self, operation: ApprovalOperation) -> bool:
        if self._approve_all:
            return True
        answer = self._input_reader(
            f"\n需要批准：{operation.title}\n{operation.detail}\n允许执行？[y/N/all] "
        )
        decision = answer.strip().lower()
        if decision in {"a", "all"}:
            self._approve_all = True
            return True
        return decision in {"y", "yes"}

    def close(self) -> None:
        return
