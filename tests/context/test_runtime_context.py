from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage

import cdex.context.runtime_context as runtime_context
from cdex.context.runtime_context import DynamicRuntimeContextMiddleware


class FakeModel:
    pass


def _request() -> ModelRequest:
    return ModelRequest(
        model=FakeModel(),
        messages=[HumanMessage(content="问题")],
        system_message=SystemMessage(content="固定系统提示词"),
        tools=[],
    )


def test_runtime_context_is_rebuilt_for_every_model_call(tmp_path, monkeypatch):
    contexts = iter(["第一次环境", "第二次环境"])
    monkeypatch.setattr(
        runtime_context, "build_runtime_context", lambda root: next(contexts)
    )
    middleware = DynamicRuntimeContextMiddleware(tmp_path)
    captured = []

    def handler(request):
        captured.append(request)
        return ModelResponse(result=[])

    original = _request()
    middleware.wrap_model_call(original, handler)
    middleware.wrap_model_call(original, handler)

    assert captured[0].system_message.content == "固定系统提示词\n\n第一次环境"
    assert captured[1].system_message.content == "固定系统提示词\n\n第二次环境"
    assert original.system_message.content == "固定系统提示词"


def test_runtime_context_contains_useful_non_sensitive_facts(tmp_path):
    content = runtime_context.build_runtime_context(tmp_path)

    assert "操作系统:" in content
    assert "CPU 架构:" in content
    assert "Python:" in content
    assert "当前时间:" in content
    assert "时区:" in content
    assert f"Workspace: {tmp_path.resolve()}" in content
    assert "路径分隔符:" in content
    assert "文件名大小写敏感:" in content
    assert "进程位数:" in content
    assert "用户名" not in content
    assert "主机名" not in content
