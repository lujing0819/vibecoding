import threading

from langchain.agents.middleware.types import ToolCallRequest

from cdex.approval import ApprovalOperation, DenyApprovalProvider
from cdex.clients.web_approval import WebApprovalProvider
from cdex.context.approval import ApprovalMiddleware


def request(name, args=None):
    return ToolCallRequest(
        tool_call={"name": name, "args": args or {}, "id": "call-1", "type": "tool_call"},
        tool=None,
        state={},
        runtime=None,
    )


def test_read_only_tool_is_automatically_allowed():
    middleware = ApprovalMiddleware(DenyApprovalProvider())
    assert middleware.wrap_tool_call(request("read_file", {"file_path": "a.py"}), lambda value: "ok") == "ok"


def test_network_tool_is_denied_without_interactive_approval():
    middleware = ApprovalMiddleware(DenyApprovalProvider())
    response = middleware.wrap_tool_call(request("web_search", {"query": "news"}), lambda value: "ok")
    assert response.status == "error"
    assert "未批准" in response.content


def test_interactive_approval_unblocks_waiting_operation():
    provider = WebApprovalProvider(timeout_seconds=1)
    result = []

    worker = threading.Thread(target=lambda: result.append(provider.request(ApprovalOperation(
        category="command", title="执行？", detail="pytest", tool="execute",
    ))))
    worker.start()
    while not provider.pending():
        threading.Event().wait(0.01)
    assert provider.resolve(provider.pending()[0]["id"], True)
    worker.join(1)
    assert result == [True]


def test_approve_all_allows_remaining_operations_until_request_ends():
    provider = WebApprovalProvider(timeout_seconds=1)
    provider.begin_request()
    result = []
    worker = threading.Thread(target=lambda: result.append(provider.request(ApprovalOperation(
        category="command", title="execute?", detail="pytest", tool="execute",
    ))))
    worker.start()
    while not provider.pending():
        threading.Event().wait(0.01)
    assert provider.resolve(provider.pending()[0]["id"], True, approve_all=True)
    worker.join(1)
    assert result == [True]
    assert provider.request(ApprovalOperation(
        category="network", title="network?", detail="search", tool="web_search",
    )) is True
    provider.end_request()
    assert provider._approve_all is False
