from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
import pytest

from cdex.config import AgentConfig, ConfigurationError, ModelConfig
from cdex.context.runtime_context import DynamicRuntimeContextMiddleware, PLAN_MODE_INSTRUCTION
from cdex.engine import AgentEngine, create_agent_engine
from cdex.events import EventDispatcher
from cdex.goal import GoalReview
from cdex.sandbox_backend import ReviewFilesystemBackend
from deepagents.backends import CompositeBackend
from deepagents.middleware.skills import SkillsMiddleware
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


def test_engine_records_only_completed_answer():
    class FakeDatabase:
        def __init__(self):
            self.turns = []

        def record_completed_turn(self, question, answer):
            self.turns.append((question, answer))

    database = FakeDatabase()
    engine = AgentEngine(
        FakeGraph(), thread_id="thread-1", conversation_database=database,
    )

    assert engine.invoke("你好") == "可以开始。"
    assert database.turns == [("你好", "可以开始。")]


def test_engine_tracks_multi_file_edits_and_rolls_back_failed_request(tmp_path, monkeypatch):
    from cdex.sandbox_backend import ProjectDockerBackend
    from deepagents.backends.protocol import ExecuteResponse
    from cdex.tasks import TaskState

    class FakeDocker:
        id = "fake"

        def close(self):
            pass

        def execute(self, command, *, timeout=None):
            return ExecuteResponse(output="ok", exit_code=0)

    class WritingGraph:
        def __init__(self, backend, fail=False):
            self.backend = backend
            self.fail = fail

        def invoke(self, payload, config):
            assert self.backend.write("/one.txt", "updated").error is None
            assert self.backend.write("/two.txt", "created").error is None
            if self.fail:
                raise RuntimeError("model failed")
            return {"messages": [payload["messages"][0], AIMessage(content="done")]}

    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", tmp_path / "sandbox")
    (tmp_path / "one.txt").write_text("original", encoding="utf-8")
    backend = ProjectDockerBackend(tmp_path, docker=FakeDocker())
    engine = AgentEngine(WritingGraph(backend), sandbox=backend, thread_id="task-test")

    assert engine.invoke("修改两个文件") == "done"
    assert backend.last_task_manager.record.state is TaskState.COMPLETED
    assert backend.last_task_manager.record.changed_files == ["one.txt", "two.txt"]
    assert backend.last_task_manager.load_plan().files_to_create == ["two.txt"]
    assert (tmp_path / "one.txt").read_text(encoding="utf-8") == "updated"

    engine._graph = WritingGraph(backend, fail=True)
    with pytest.raises(RuntimeError, match="model failed"):
        engine.invoke("再修改两个文件")
    assert backend.last_task_manager.record.state is TaskState.CANCELLED
    assert (tmp_path / "one.txt").read_text(encoding="utf-8") == "updated"
    assert (tmp_path / "two.txt").read_text(encoding="utf-8") == "created"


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


def test_engine_stream_forwards_nested_events():
    dispatcher = EventDispatcher()
    engine = AgentEngine(NestedEventGraph(dispatcher), event_dispatcher=dispatcher)
    events = []

    list(engine.stream("读取 README", progress_callback=events.append))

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


@pytest.mark.parametrize("stream", [False, True])
def test_plan_command_applies_to_the_current_turn_only(tmp_path, stream):
    requests = []

    class Model(FakeListChatModel):
        def _call(self, messages, **kwargs):
            requests.append(messages)
            return super()._call(messages, **kwargs)

    graph = create_agent(
        Model(responses=["完成"], disable_streaming=True),
        middleware=[DynamicRuntimeContextMiddleware(tmp_path)],
        checkpointer=InMemorySaver(),
    )
    engine = AgentEngine(graph)
    run = (lambda message: list(engine.stream(message))[-1]) if stream else engine.invoke

    assert run("/plan") == "用法：/plan <任务>"
    assert run("/plan\t检查文件") == "完成"
    assert run("后续问题") == "完成"
    assert len(requests) == 2
    assert PLAN_MODE_INSTRUCTION in requests[0][0].content
    assert PLAN_MODE_INSTRUCTION not in requests[1][0].content
    assert [message.content for message in requests[1] if isinstance(message, HumanMessage)] == [
        "检查文件", "后续问题",
    ]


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


def test_engine_reports_when_docker_and_wsl_are_unavailable(monkeypatch, tmp_path):
    captured = {}

    def unavailable_sandbox(**kwargs):
        captured.update(kwargs)
        raise DockerError("daemon unavailable")

    monkeypatch.setattr("cdex.sandbox_backend.DockerSandbox", unavailable_sandbox)

    def unavailable_wsl(**kwargs):
        from cdex.wsl_sandbox import WslSandboxError

        raise WslSandboxError("WSL2 unavailable")

    monkeypatch.setattr("cdex.sandbox_backend.WslSandbox", unavailable_wsl)
    config = AgentConfig(
        model=ModelConfig(
            model_name="test-model",
            api_key="test-key",
            base_url="https://example.test/v1",
        ),
        project_root=tmp_path,
    )

    with pytest.raises(ConfigurationError, match="Docker .*daemon unavailable.*WSL2 unavailable"):
        create_agent_engine(config=config)

    assert captured["shared_dir"].name == "sandbox"
    assert captured["shared_dir"].parent.name == ".cdex"


def test_review_engine_uses_separate_read_only_graph_without_memory(tmp_path, monkeypatch):
    config = AgentConfig(
        model=ModelConfig(model_name="test", api_key="key", base_url="https://example.test/v1"),
        project_root=tmp_path,
    )
    captured = []

    def fake_agent(**kwargs):
        captured.append(kwargs)
        return object()

    monkeypatch.setattr("cdex.engine.create_deep_agent", fake_agent)
    monkeypatch.setattr("cdex.engine.ProjectDockerBackend", lambda **kwargs: pytest.fail("Docker was started"))
    monkeypatch.setattr("cdex.engine.build_agent_tools", lambda *args, **kwargs: pytest.fail("default tools were loaded"))
    monkeypatch.setattr("cdex.engine.MCPManager", lambda *args, **kwargs: pytest.fail("MCP was started"))

    first = create_agent_engine(config=config, review_mode=True)
    second = create_agent_engine(config=config, review_mode=True)
    first.close()
    second.close()

    assert first.thread_id != second.thread_id
    assert all(settings["tools"] == [] and settings["middleware"] == [] for settings in captured)
    assert all(settings["checkpointer"] is None for settings in captured)
    assert all(isinstance(settings["backend"], ReviewFilesystemBackend) for settings in captured)
    assert all(settings["skills"] is None for settings in captured)
    assert first._memory_scheduler is None
    assert first._compression_middleware is None


def test_main_agent_loads_system_and_user_skills_but_review_does_not(tmp_path, monkeypatch):
    system_root = tmp_path / "system-skills"
    rsi_root = tmp_path / "home" / ".cdex" / "rsi_skills"
    user_root = tmp_path / "home" / ".cdex" / "skills"
    system_skill = system_root / "system-example" / "SKILL.md"
    user_skill = user_root / "user-example" / "SKILL.md"
    rsi_skill = rsi_root / "rsi-example" / "SKILL.md"
    system_skill.parent.mkdir(parents=True)
    user_skill.parent.mkdir(parents=True)
    rsi_skill.parent.mkdir(parents=True)
    system_skill.write_text("---\nname: system-example\ndescription: System skill\n---\nSystem instructions", encoding="utf-8")
    user_skill.write_text("---\nname: user-example\ndescription: User skill\n---\nUser instructions", encoding="utf-8")
    rsi_skill.write_text("---\nname: rsi-example\ndescription: RSI skill\n---\nRSI instructions", encoding="utf-8")
    monkeypatch.setattr("cdex.engine.SYSTEM_SKILLS_ROOT", system_root)
    monkeypatch.setattr("cdex.engine.RSI_SKILLS_ROOT", rsi_root)
    monkeypatch.setattr("cdex.engine.USER_SKILLS_ROOT", user_root)
    captured = []

    class FakeBackend:
        def close(self):
            pass

    class FakeMcp:
        def start(self):
            return type("Startup", (), {"tools": (), "warnings": ()})()

        def close(self):
            pass

    monkeypatch.setattr("cdex.engine.ProjectDockerBackend", lambda **kwargs: FakeBackend())
    monkeypatch.setattr("cdex.engine.MCPManager", lambda config: FakeMcp())
    monkeypatch.setattr("cdex.engine.build_agent_tools", lambda *args, **kwargs: ())
    monkeypatch.setattr("cdex.engine.create_deep_agent", lambda **kwargs: captured.append(kwargs) or object())
    config = AgentConfig(
        model=ModelConfig(model_name="test", api_key="key", base_url="https://example.test/v1"),
        project_root=tmp_path,
    )

    main = create_agent_engine(config=config, memory_prompt_path=None)
    review = create_agent_engine(config=config, review_mode=True)
    try:
        backend = captured[0]["backend"]
        assert isinstance(backend, CompositeBackend)
        assert captured[0]["skills"] is None
        skills_middleware = next(item for item in captured[0]["middleware"] if isinstance(item, SkillsMiddleware))
        assert skills_middleware.sources == [
            "/__cdex_system_skills/", "/__cdex_rsi_skills/", "/__cdex_user_skills/",
        ]
        assert "run_skill" in skills_middleware.system_prompt_template
        assert backend.read("/__cdex_system_skills/system-example/SKILL.md").error
        assert backend.read("/__cdex_user_skills/user-example/SKILL.md").error
        assert backend.read("/__cdex_rsi_skills/rsi-example/SKILL.md").error
        metadata = backend.download_files(["/__cdex_user_skills/user-example/SKILL.md"])[0].content
        assert b"description: User skill" in metadata
        assert b"User instructions" not in metadata
        assert backend.write("/__cdex_user_skills/new.txt", "blocked").error
        assert not (user_root / "new.txt").exists()
        assert captured[1]["skills"] is None
        assert isinstance(captured[1]["backend"], ReviewFilesystemBackend)
    finally:
        main.close()
        review.close()


def test_engine_returns_structured_review_without_recording():
    class ReviewGraph:
        def invoke(self, payload, config):
            assert "审核" in payload["messages"][0].content
            return {"structured_response": GoalReview(passed=False, feedback="缺少主题")}

    engine = AgentEngine(ReviewGraph(), thread_id="review")
    result = engine.invoke_structured("审核邮件")

    assert result == GoalReview(passed=False, feedback="缺少主题")

