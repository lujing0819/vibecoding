"""拦截网络、安装依赖和未知外部工具。"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage

from cdex.approval import ApprovalOperation, ApprovalProvider


# 纯读取和代码导航工具不会修改工作区、启动外部进程或访问外部网络，
# 因此可由本中间件直接放行，无需用户逐次确认。
READ_ONLY_TOOLS = frozenset({
    "ls", "read_file", "glob", "grep", "query_read_file", "semantic_search",
    "memory_read", "lsp_definition", "lsp_references", "lsp_hover",
    "lsp_document_symbols", "lsp_workspace_symbols", "lsp_call_hierarchy",
})
# 这些工具虽然可能修改文件或执行代码，但需要结合具体文件路径、命令内容和
# workspace 配置判断风险；它们由 ProjectDockerBackend 做细粒度审批和沙箱隔离，
# 此处直接放行可以避免同一次操作在中间件和 backend 两层重复弹窗。
WORKSPACE_EDIT_TOOLS = frozenset({"write_file", "edit_file", "code_tool", "local_execute"})
# 明确访问外部网络的工具必须在执行前取得用户许可。
NETWORK_TOOLS = frozenset({"web_search"})
# 安装外部 Skill 或依赖会引入新代码和能力，必须在执行前取得用户许可。
INSTALL_TOOLS = frozenset({"install_skill"})
# 编排类工具本身只负责进入子 Agent 或 Skill 流程；内部实际工具调用仍会挂载
# ApprovalMiddleware，并按真实操作再次判断，因此外层不对编排动作重复审批。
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
