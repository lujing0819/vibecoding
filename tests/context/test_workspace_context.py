from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage

import cdex.context.workspace_context as workspace_context
from cdex.context.workspace_context import DynamicWorkspaceContextMiddleware


class FakeModel:
    pass


def _request() -> ModelRequest:
    return ModelRequest(
        model=FakeModel(),
        messages=[HumanMessage(content="问题")],
        system_message=SystemMessage(content="固定系统提示词"),
        tools=[],
    )


def test_workspace_summary_is_rebuilt_for_every_model_call(tmp_path, monkeypatch):
    summaries = iter(["第一次摘要", "第二次摘要"])
    monkeypatch.setattr(
        workspace_context, "build_workspace_summary", lambda root: next(summaries)
    )
    middleware = DynamicWorkspaceContextMiddleware(tmp_path)
    captured = []

    def handler(request):
        captured.append(request)
        return ModelResponse(result=[])

    original = _request()
    middleware.wrap_model_call(original, handler)
    middleware.wrap_model_call(original, handler)

    assert captured[0].system_message.content == "固定系统提示词\n\n第一次摘要"
    assert captured[1].system_message.content == "固定系统提示词\n\n第二次摘要"
    assert original.system_message.content == "固定系统提示词"
    assert original.messages == [HumanMessage(content="问题")]


def test_workspace_summary_failure_does_not_block_model_call(tmp_path, monkeypatch):
    monkeypatch.setattr(
        workspace_context,
        "build_workspace_summary",
        lambda root: (_ for _ in ()).throw(OSError("scan failed")),
    )
    middleware = DynamicWorkspaceContextMiddleware(tmp_path)
    original = _request()
    captured = []

    middleware.wrap_model_call(
        original,
        lambda request: captured.append(request) or ModelResponse(result=[]),
    )

    assert captured == [original]
