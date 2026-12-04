from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool

from cdex.events import EventDispatcher
from cdex.tools.subagent import SubagentResult, create_subagent_tool


class FakeSubagentGraph:
    def stream(self, payload, stream_mode):
        assert stream_mode == "values"
        assert payload["messages"][0].content == "修改 API 并运行测试"
        yield {
            "messages": [],
            "structured_response": SubagentResult(
                completed="API 已修改",
                changed_files=["src/api.py"],
                verification="测试通过",
                unresolved=[],
            ),
        }


def test_subagent_tool_accepts_input_and_returns_result():
    captured = {}
    shared_tool = StructuredTool.from_function(
        func=lambda value: value,
        name="shared_tool",
        description="shared",
    )

    def agent_factory(**kwargs):
        captured.update(kwargs)
        return FakeSubagentGraph()

    tool = create_subagent_tool(
        "model",
        "backend",
        tools=[shared_tool],
        agent_factory=agent_factory,
    )

    assert tool.invoke({"input": "修改 API 并运行测试"}) == (
        "完成内容：API 已修改\n"
        "改动文件：src/api.py\n"
        "验证结果：测试通过\n"
        "未解决问题：无"
    )
    assert captured["tools"] == [shared_tool]
    assert all(item.name != "subagent" for item in captured["tools"])
    assert captured["name"] == "cdex-subagent"
    assert captured["response_format"] is SubagentResult
    assert "不能创建或调用其他 subagent" in captured["system_prompt"]
    assert "不要主动读取长期记忆" in captured["system_prompt"]
    assert "不得包含长期记忆" in tool.description


def test_subagent_streams_progress_to_dispatcher():
    dispatcher = EventDispatcher()
    events = []

    class Graph:
        def stream(self, payload, stream_mode):
            assert stream_mode == "values"
            message = AIMessage(content="正在检查", id="step-1", tool_calls=[{
                "name": "read_file", "args": {"file_path": "README.md"}, "id": "call-1",
            }])
            yield {"messages": [payload["messages"][0], message]}
            yield {"messages": [payload["messages"][0], message, ToolMessage(
                content="done", name="read_file", tool_call_id="call-1", id="result-1",
            )], "structured_response": SubagentResult(completed="完成", verification="通过")}

    tool = create_subagent_tool("model", "backend", event_dispatcher=dispatcher, agent_factory=lambda **kwargs: Graph())
    with dispatcher.bind(events.append):
        tool.invoke({"input": "执行任务"})

    assert [event["type"] for event in events] == [
        "sub_agent_start", "sub_agent_text", "sub_agent_tool_start", "sub_agent_tool_end", "sub_agent_end",
    ]
    assert all(event["source"] == "sub_agent" for event in events)
