"""命令行客户端使用的同步终端审批。"""

from __future__ import annotations

from collections.abc import Callable

from cdex.approval import ApprovalEventSink, ApprovalOperation


class CliApprovalProvider:
    def __init__(self, input_reader: Callable[[str], str] = input) -> None:
        self._input_reader = input_reader

    def set_event_sink(self, sink: ApprovalEventSink | None) -> None:
        return

    def request(self, operation: ApprovalOperation) -> bool:
        answer = self._input_reader(
            f"\n需要批准：{operation.title}\n{operation.detail}\n允许执行？[y/N] "
        )
        return answer.strip().lower() in {"y", "yes"}

    def close(self) -> None:
        return
