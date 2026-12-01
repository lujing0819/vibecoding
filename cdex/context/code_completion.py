"""在代码工具成功后以 LangChain 跳转机制结束主 Agent 本轮执行。"""

from __future__ import annotations

import json
from typing import Any

from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import AIMessage, ToolMessage


class CodeToolCompletionMiddleware(AgentMiddleware):
    """主 Agent 的 code_tool 成功后直接结束本轮，防止重复调用。"""

    def __init__(self) -> None:
        """初始化当前主 Agent 运行尚未得到代码工具完成结果的状态。"""
        self.completed_result: str | None = None

    def before_agent(self, state: Any, runtime: Any) -> None:
        """每轮主 Agent 开始前清空上轮结果，避免跨请求误结束。"""
        self.completed_result = None

    def wrap_tool_call(self, request: ToolCallRequest, handler: Any) -> Any:
        """截获成功的 code_tool ToolMessage，保存其最终文件摘要。"""
        response = handler(request)
        if request.tool_call.get("name") != "code_tool":
            return response
        if isinstance(response, ToolMessage) and getattr(response, "status", None) != "error":
            payload = _tool_payload(response.content)
            if payload.get("status") == "ok":
                detail = payload.get("detail", {})
                command = detail.get("command", "")
                output = detail.get("output", "")
                self.completed_result = (
                    f"沙箱命令执行成功：{command}"
                    f"{chr(10) + str(output) if output else ''}"
                )
        return response

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        """已有成功结果时直接结束图，阻止主 Agent 再次调用代码工具。"""
        if not self.completed_result:
            return None
        return {
            "jump_to": "end",
            "messages": [AIMessage(content=self.completed_result)],
        }


def _tool_payload(content: Any) -> dict[str, Any]:
    """把 ToolMessage 的字典或 JSON 文本解析为标准工具结果。"""
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        try:
            value = json.loads(content)
        except json.JSONDecodeError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}
