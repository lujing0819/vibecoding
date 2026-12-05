"""拦截网络、安装依赖和未知外部工具。"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage

from cdex.approval import ApprovalOperation, ApprovalProvider


READ_ONLY_TOOLS = frozenset({
    "ls", "read_file", "glob", "grep", "query_read_file", "semantic_search",
    "memory_read", "lsp_definition", "lsp_references", "lsp_hover",
    "lsp_document_symbols", "lsp_workspace_symbols", "lsp_call_hierarchy",
})
WORKSPACE_EDIT_TOOLS = frozenset({"write_file", "edit_file", "code_tool", "local_execute"})
NETWORK_TOOLS = frozenset({"web_search"})
INSTALL_TOOLS = frozenset({"install_skill"})
PASSTHROUGH_TOOLS = frozenset({"subagent", "run_skill", "search_skill"})


class ApprovalMiddleware(AgentMiddleware):
    def __init__(self, provider: ApprovalProvider) -> None:
        self.provider = provider

    def wrap_tool_call(self, request: ToolCallRequest, handler: Any) -> Any:
        name = str(request.tool_call.get("name", "unknown"))
        if name in READ_ONLY_TOOLS | WORKSPACE_EDIT_TOOLS | PASSTHROUGH_TOOLS | {"execute"}:
            return handler(request)
        args = request.tool_call.get("args")
        arguments = args if isinstance(args, dict) else {}
        if name in NETWORK_TOOLS:
            category, title = "network", "允许访问网络？"
        elif name in INSTALL_TOOLS:
            category, title = "dependency_install", "允许安装外部技能或依赖？"
        else:
            category, title = "external_tool", f"允许调用外部工具 {name}？"
        approved = self.provider.request(ApprovalOperation(
            category=category, title=title, detail=_detail(name, arguments),
            tool=name, arguments=arguments,
        ))
        if approved:
            return handler(request)
        return ToolMessage(
            content=f"用户未批准操作：{title}",
            tool_call_id=str(request.tool_call.get("id", "")),
            name=name, status="error",
        )


def _detail(name: str, arguments: dict[str, Any]) -> str:
    for key in ("command", "query", "url", "owner_repo", "file_path", "path"):
        value = arguments.get(key)
        if value:
            return f"{name}: {value}"
    return f"调用工具 {name}"
