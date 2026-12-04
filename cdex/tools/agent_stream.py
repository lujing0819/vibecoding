"""流式执行子 Agent，并转发不含用户输入的过程事件。"""

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from cdex.events import EventDispatcher


def stream_sub_agent(graph: Any, prompt: str, dispatcher: EventDispatcher | None) -> dict[str, Any]:
    """消费子图的状态流，同时报告模型输出与工具调用。"""
    seen_messages: set[str] = set()
    result: dict[str, Any] = {}
    if dispatcher is not None:
        dispatcher.emit({"type": "sub_agent_start", "source": "sub_agent"})
    try:
        for state in graph.stream({"messages": [HumanMessage(content=prompt)]}, stream_mode="values"):
            result = state
            for message in state.get("messages", []):
                message_id = message.id or str(id(message))
                if message_id in seen_messages:
                    continue
                seen_messages.add(message_id)
                if dispatcher is None:
                    continue
                if isinstance(message, AIMessage):
                    content = str(message.text).strip()
                    if content:
                        dispatcher.emit({"type": "sub_agent_text", "source": "sub_agent", "text": content})
                    for call in message.tool_calls:
                        dispatcher.emit({"type": "sub_agent_tool_start", "source": "sub_agent", "tool": call.get("name", "unknown")})
                elif isinstance(message, ToolMessage):
                    dispatcher.emit({
                        "type": "sub_agent_tool_end",
                        "source": "sub_agent",
                        "tool": message.name or "unknown",
                        "status": "failed" if getattr(message, "status", None) == "error" else "success",
                    })
    finally:
        if dispatcher is not None:
            dispatcher.emit({"type": "sub_agent_end", "source": "sub_agent"})
    return result
