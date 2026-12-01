from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
import pytest

from cdex.config import AgentConfig, ConfigurationError, ModelConfig
from cdex.engine import AgentEngine, create_agent_engine
from cdex.events import EventDispatcher
from deepagents_docker import DockerError


class FakeGraph:
    def invoke(self, payload, config):
        assert payload["messages"][0].content == "你好"
        assert config["configurable"]["thread_id"] == "thread-1"
        return {"messages": [HumanMessage(content="你好"), AIMessage(content="可以开始。")]} 


class FakeScheduler:
    def __init__(self):
        self.notifications = 0

    def notify(self):
        self.notifications += 1
        return False


class FakeStreamingGraph:
    def stream(self, payload, config, stream_mode):
        human_message = payload["messages"][0]
        tool_call = AIMessage(
            content="正在读取文件",
            id="ai-tool",
            tool_calls=[{"name": "read_file", "args": {"path": "README.md"}, "id": "call-1"}],
        )
        tool_result = ToolMessage(
            content="README content",
            name="read_file",
            tool_call_id="call-1",
            id="tool-result",
        )
        final_answer = AIMessage(content="读取完成。", id="ai-final")
        yield {"messages": [human_message]}
        yield {"messages": [human_message, tool_call]}
        yield {"messages": [human_message, tool_call, tool_result]}
        yield {"messages": [human_message, tool_call, tool_result, final_answer]}


class FakeSandbox:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeCompressionMiddleware:
    def __init__(self, compressed=True, has_summary=False):
        self.compressed = compressed
        self.summary_exists = has_summary
        self.reset_calls = 0
        self.messages = None

    def reset(self):
        self.reset_calls += 1

    def compress_now(self, messages):
        self.messages = messages
        return self.compressed

    def has_summary(self):
        return self.summary_exists


class StatefulGraph:
    def __init__(self):
        self.invocations = 0
        self.messages = [HumanMessage(content="旧问题", id="old-user")]

    def invoke(self, payload, config):
        self.invocations += 1
        return {"messages": [*payload["messages"], AIMessage(content="ok")]}

    def get_state(self, config):
        return type("State", (), {"values": {"messages": self.messages}})()


class EmptyCheckpointGraph(StatefulGraph):
    def get_state(self, config):
        return type("State", (), {"values": {}})()


class NestedEventGraph(FakeStreamingGraph):
    def __init__(self, dispatcher):
        self.dispatcher = dispatcher

    def stream(self, payload, config, stream_mode):
        self.dispatcher.emit({"type": "nested_model", "source": "code_tool", "call": 1})
        yield from super().stream(payload, config, stream_mode)


def test_engine_invokes_graph_and_returns_last_ai_message():
    scheduler = FakeScheduler()
    engine = AgentEngine(FakeGraph(), thread_id="thread-1", memory_scheduler=scheduler)

    assert engine.invoke("你好") == "可以开始。"
    assert scheduler.notifications == 1


def test_engine_does_not_print_progress(capsys):
    scheduler = FakeScheduler()
    engine = AgentEngine(FakeStreamingGraph(), memory_scheduler=scheduler)

    assert engine.invoke("读取 README") == "读取完成。"

    assert capsys.readouterr().out == ""
    assert scheduler.notifications == 1


def test_engine_reports_structured_progress_events():
    events = []
    engine = AgentEngine(FakeStreamingGraph())

    assert engine.invoke("读取 README", progress_callback=events.append) == "读取完成。"

    assert events == [
        {
            "type": "tool_start",
            "mode": "普通模式",
            "tool": "read_file",
        },
        {
            "type": "tool_end",
            "mode": "普通模式",
            "tool": "read_file",
            "status": "success",
        },
        {"type": "agent", "mode": "普通模式", "text": "读取完成。"},
    ]


def test_engine_forwards_nested_tool_events_through_same_callback():
    dispatcher = EventDispatcher()
    engine = AgentEngine(NestedEventGraph(dispatcher), event_dispatcher=dispatcher)
    events = []

    engine.invoke("读取 README", progress_callback=events.append)

    assert events[0] == {"type": "nested_model", "source": "code_tool", "call": 1}


def test_engine_marks_subagent_calls_as_plan_mode():
    message = AIMessage(
        content="这是一个超过二十个字符的中间过程对话内容，需要被截断",
        tool_calls=[{"name": "subagent", "args": {"input": "很长的任务"}, "id": "call-1"}],
    )

    from cdex.engine import _execution_mode

    mode = _execution_mode(message)

    assert mode == "plan模式"


def test_engine_reports_every_parallel_tool_without_arguments():
    from cdex.engine import _progress_events

    events = _progress_events(AIMessage(
        content="",
        tool_calls=[
            {"name": "execute", "args": {"command": "secret command"}, "id": "call-1"},
            {"name": "write_file", "args": {"content": "secret code"}, "id": "call-2"},
        ],
    ), "普通模式")

    assert events == [
        {"type": "tool_start", "mode": "普通模式", "tool": "execute"},
        {"type": "tool_start", "mode": "普通模式", "tool": "write_file"},
    ]
    assert "secret" not in str(events)


def test_engine_rejects_empty_message():
    engine = AgentEngine(FakeGraph())

    try:
        engine.invoke("   ")
    except ValueError as error:
        assert "不能为空" in str(error)
    else:
        raise AssertionError("empty message should fail")


def test_clear_switches_thread_and_resets_compression_without_calling_model():
    graph = StatefulGraph()
    compression = FakeCompressionMiddleware()
    engine = AgentEngine(graph, thread_id="old-thread", compression_middleware=compression)

    assert engine.invoke("  /clear  ") == "上下文已清除。"
    assert engine.thread_id != "old-thread"
    assert compression.reset_calls == 1
    assert graph.invocations == 0


def test_compress_uses_current_state_without_adding_a_user_turn():
    graph = StatefulGraph()
    compression = FakeCompressionMiddleware()
    engine = AgentEngine(graph, compression_middleware=compression)

    assert engine.invoke("/compress") == "上下文压缩已完成。"
    assert compression.messages == graph.messages
    assert graph.invocations == 0


def test_compress_falls_back_to_last_complete_graph_result():
    graph = EmptyCheckpointGraph()
    compression = FakeCompressionMiddleware()
    engine = AgentEngine(graph, compression_middleware=compression)
    engine._conversation_messages = [
        HumanMessage(content=f"问题 {number}", id=f"u{number}")
        for number in range(1, 5)
    ]

    assert engine.invoke("/compress") == "上下文压缩已完成。"
    assert len(compression.messages) == 4


def test_compress_reports_detected_turn_count_when_history_is_short():
    graph = EmptyCheckpointGraph()
    compression = FakeCompressionMiddleware(compressed=False)
    engine = AgentEngine(graph, compression_middleware=compression)
    engine._conversation_messages = [HumanMessage(content="问题", id="u1")]

    assert engine.invoke("/compress") == (
        "当前检测到 1 轮用户对话，没有足够的历史上下文可压缩。"
    )


def test_compress_reports_when_history_is_already_compressed():
    graph = EmptyCheckpointGraph()
    compression = FakeCompressionMiddleware(compressed=False, has_summary=True)
    engine = AgentEngine(graph, compression_middleware=compression)
    engine._conversation_messages = [
        HumanMessage(content=f"问题 {number}", id=f"u{number}")
        for number in range(1, 6)
    ]

    assert engine.invoke("/compress") == "历史上下文已经压缩，无需重复压缩。"


def test_unknown_slash_input_is_sent_to_model():
    graph = StatefulGraph()
    engine = AgentEngine(graph)

    assert engine.invoke("/unknown") == "ok"
    assert graph.invocations == 1


def test_engine_closes_docker_sandbox():
    sandbox = FakeSandbox()
    engine = AgentEngine(FakeGraph(), sandbox=sandbox)

    engine.close()

    assert sandbox.closed is True


def test_engine_does_not_fallback_when_docker_is_unavailable(monkeypatch, tmp_path):
    captured = {}

    def unavailable_sandbox(**kwargs):
        captured.update(kwargs)
        raise DockerError("daemon unavailable")

    monkeypatch.setattr("cdex.sandbox_backend.DockerSandbox", unavailable_sandbox)
    config = AgentConfig(
        model=ModelConfig(
            model_name="test-model",
            api_key="test-key",
            base_url="https://example.test/v1",
        ),
        project_root=tmp_path,
    )

    with pytest.raises(ConfigurationError, match="Docker .*daemon unavailable"):
        create_agent_engine(config=config)

    assert captured["shared_dir"].name == "sandbox"
    assert captured["shared_dir"].parent.name == "cdex"

