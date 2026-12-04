"""验证 skill 正文只进入一次性执行图。"""

import asyncio

from langchain_core.messages import AIMessage

from cdex.events import EventDispatcher
from cdex.tools.run_skill import create_run_skill_tool
from cdex.tools.subagent import SubagentResult
from cdex.sandbox_backend import SkillIndexBackend
from deepagents.middleware.skills import _list_skills


def test_run_skill_isolates_body_and_recreates_graph(tmp_path):
    root = tmp_path / "skills"
    skill = root / "example" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: example\ndescription: Example\n---\nSECRET WORKFLOW", encoding="utf-8")
    calls = []

    class Graph:
        def stream(self, payload, stream_mode):
            assert stream_mode == "values"
            assert "SECRET WORKFLOW" in payload["messages"][0].content
            assert 'directory="/__skills/example"' in payload["messages"][0].content
            calls.append("invoke")
            yield {"structured_response": SubagentResult(completed="完成", verification="通过")}

    def factory(**kwargs):
        calls.append(kwargs)
        return Graph()

    tool = create_run_skill_tool("model", "backend", skill_roots=[root], skill_sources=["/__skills/"], agent_factory=factory)
    first = tool.invoke({"skill_name": "example", "task": "处理任务"})
    second = tool.invoke({"skill_name": "example", "task": "再次处理"})

    assert "SECRET WORKFLOW" not in first + second
    assert len([call for call in calls if isinstance(call, dict)]) == 2
    assert all("checkpointer" not in call for call in calls if isinstance(call, dict))


def test_run_skill_rejects_unknown_skill(tmp_path):
    tool = create_run_skill_tool("model", "backend", skill_roots=[tmp_path])
    try:
        tool.invoke({"skill_name": "missing", "task": "处理"})
    except ValueError as error:
        assert "未找到" in str(error)
    else:
        raise AssertionError("未知 skill 不应运行")


def test_skill_index_exposes_metadata_without_body(tmp_path):
    skill = tmp_path / "example" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("---\nname: example\ndescription: Example skill\nmetadata:\n  private: hidden\n---\nSECRET WORKFLOW", encoding="utf-8")
    backend = SkillIndexBackend(tmp_path)

    metadata = _list_skills(backend, "/")

    assert [(item["name"], item["description"]) for item in metadata] == [("example", "Example skill")]
    assert backend.read("/example/SKILL.md").error
    assert backend.grep("SECRET").error
    assert asyncio.run(backend.agrep("SECRET")).error
    assert asyncio.run(backend.aread("/example/SKILL.md")).error
    assert b"SECRET WORKFLOW" not in backend.download_files(["/example/SKILL.md"])[0].content
    assert b"hidden" not in backend.download_files(["/example/SKILL.md"])[0].content


def test_run_skill_streams_progress_without_exposing_body(tmp_path):
    skill = tmp_path / "example" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("---\nname: example\ndescription: Example\n---\nSECRET WORKFLOW", encoding="utf-8")
    dispatcher = EventDispatcher()
    events = []

    class Graph:
        def stream(self, payload, stream_mode):
            yield {"messages": payload["messages"]}
            yield {"messages": [*payload["messages"], AIMessage(
                content="开始执行", id="assistant-1",
            )], "structured_response": SubagentResult(completed="完成", verification="通过")}

    tool = create_run_skill_tool(
        "model", "backend", skill_roots=[tmp_path], event_dispatcher=dispatcher,
        agent_factory=lambda **kwargs: Graph(),
    )
    with dispatcher.bind(events.append):
        tool.invoke({"skill_name": "example", "task": "处理"})

    assert [event["type"] for event in events] == ["sub_agent_start", "sub_agent_text", "sub_agent_end"]
    assert all("SECRET WORKFLOW" not in str(event) for event in events)
