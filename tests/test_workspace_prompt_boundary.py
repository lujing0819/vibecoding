from cdex.config import AgentConfig, ModelConfig
from cdex.engine import create_agent_engine
from cdex.prompts.loader import WORKSPACE_PROMPT_BOUNDARY, WORKSPACE_PROMPT_END_BOUNDARY


def test_workspace_prompt_has_explicit_security_boundary(tmp_path, monkeypatch):
    config = AgentConfig(
        model=ModelConfig(
            model_name="test",
            api_key="key",
            base_url="https://example.test/v1",
        ),
        project_root=tmp_path,
        system_prompt="项目只使用 Python 标准库。",
    )
    captured = {}

    class FakeBackend:
        def close(self):
            pass

    class FakeMcp:
        tools = ()
        warnings = ()

        def start(self):
            return self

        def close(self):
            pass

    def fake_agent(**kwargs):
        captured.update(kwargs)
        class Graph:
            pass
        return Graph()

    monkeypatch.setattr("cdex.engine.ProjectDockerBackend", lambda **kwargs: FakeBackend())
    monkeypatch.setattr("cdex.engine.MCPManager", lambda config: FakeMcp())
    monkeypatch.setattr("cdex.engine.create_deep_agent", fake_agent)

    engine = create_agent_engine(config=config, memory_prompt_path=None)
    try:
        prompt = captured["system_prompt"]
    finally:
        engine.close()

    assert WORKSPACE_PROMPT_BOUNDARY in prompt
    assert WORKSPACE_PROMPT_END_BOUNDARY in prompt
    assert "项目只使用 Python 标准库。" in prompt
