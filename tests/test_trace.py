import json
from concurrent.futures import Future

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from cdex.engine import AgentEngine
from cdex.trace import submit_trace


class TraceGraph:
    def stream(self, payload, config, stream_mode):
        user = payload["messages"][0]
        tool_call = AIMessage(content="读取中", id="tool-call", tool_calls=[
            {"name": "read_file", "args": {"file_path": "notes.txt"}, "id": "call-1"},
        ])
        tool_result = ToolMessage(content="文件内容", tool_call_id="call-1", id="tool-result")
        answer = AIMessage(content="完成", id="answer")
        yield {"messages": [user]}
        yield {"messages": [user, tool_call]}
        yield {"messages": [user, tool_call, tool_result]}
        yield {"messages": [user, tool_call, tool_result, answer]}


def test_normal_trace_is_queued_after_completion_and_contains_tool_messages(tmp_path, monkeypatch):
    submitted = []
    future = Future()
    future.set_result(tmp_path / "trace.json")
    monkeypatch.setattr("cdex.engine.submit_trace", lambda trace: submitted.append(trace) or future)
    engine = AgentEngine(TraceGraph(), record_trace=True, project_root=tmp_path)

    assert engine.invoke("读取文件") == "完成"
    assert len(submitted) == 1
    assert submitted[0]["mode"] == "normal"
    assert submitted[0]["workspace"] == str(tmp_path)
    assert [message.type for message in submitted[0]["messages"]] == ["human", "ai", "tool", "ai"]
    assert submitted[0]["messages"][2].content == "文件内容"


def test_stream_sends_trace_to_goal_collector_without_writing(tmp_path, monkeypatch):
    monkeypatch.setattr("cdex.engine.submit_trace", lambda trace: (_ for _ in ()).throw(AssertionError("wrote early")))
    engine = AgentEngine(TraceGraph(), record_trace=True, project_root=tmp_path)
    traces = []

    assert list(engine.stream("处理文件", trace_sink=traces.append)) == ["读取中", "完成"]
    assert len(traces) == 1
    assert traces[0]["answer"] == "完成"
    assert traces[0]["messages"][0].content == "处理文件"


def test_trace_writer_creates_utf8_json_async(tmp_path):
    future = submit_trace({"mode": "goal", "goal": "写邮件", "status": "passed",
                           "attempts": [{"messages": [HumanMessage(content="你好")]}]}, tmp_path)
    path = future.result(timeout=5)

    assert path.parent == tmp_path
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["goal"] == "写邮件"
    assert stored["attempts"][0]["messages"][0]["content"] == "你好"
    assert not list(tmp_path.glob("*.tmp"))


def test_scheduled_run_disables_trace(tmp_path, monkeypatch):
    monkeypatch.setattr("cdex.engine.submit_trace", lambda trace: (_ for _ in ()).throw(AssertionError("scheduled trace")))
    engine = AgentEngine(TraceGraph(), record_trace=True, project_root=tmp_path)

    assert engine.invoke("定时检查", trace_enabled=False) == "完成"
