import pytest

from cdex.config import ConfigurationError, ensure_project_config, load_config


def write_env(path, content):
    path.write_text(content, encoding="utf-8")


def test_load_config_reads_model_and_search_from_env_file(tmp_path):
    env_path = tmp_path / ".env"
    write_env(
        env_path,
        """
        BAILIAN_API_KEY=model-secret
        BAILIAN_BASE_URL=https://model.example/v1
        MODEL=test-model
        MODEL_TEMPERATURE=0.2
        DEEPSEEK_API_KEY=search-secret
        DEEPSEEK_BASE_URL=https://search.example
        DEEPSEEK_SEARCH_TIMEOUT=12
        """,
    )

    config = load_config(tmp_path, env_path=env_path)

    assert config.model.model_name == "test-model"
    assert config.model.api_key == "model-secret"
    assert config.model.base_url == "https://model.example/v1"
    assert config.model.temperature == 0.2
    assert config.model.embedding_model == "qwen3.7-text-embedding-flash"
    assert config.model.rerank_model == "qwen3-rerank"
    assert config.search.api_key == "search-secret"
    assert config.search.base_url == "https://search.example"
    assert config.search.timeout_seconds == 12


def test_json_model_settings_do_not_override_env_file(tmp_path):
    (tmp_path / ".codex.json").write_text(
        '{"llm":{"model_name":"json-model","api_key":"json-key"}}',
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(
        env_path,
        "MODEL=env-model\nBAILIAN_API_KEY=env-key\nBAILIAN_BASE_URL=https://env.example/v1\n",
    )

    config = load_config(tmp_path, env_path=env_path)

    assert config.model.model_name == "env-model"
    assert config.model.api_key == "env-key"


def test_load_config_reports_missing_model_settings(tmp_path):
    env_path = tmp_path / ".env"
    write_env(env_path, "BAILIAN_BASE_URL=https://model.example/v1\n")

    with pytest.raises(ConfigurationError, match="model_name, api_key"):
        load_config(tmp_path, env_path=env_path)


def test_load_config_requires_env_file(tmp_path):
    with pytest.raises(ConfigurationError, match="找不到环境配置文件"):
        load_config(tmp_path, env_path=tmp_path / "missing.env")


def test_load_config_reads_mcp_servers_and_expands_env(tmp_path):
    mcp_path = tmp_path / "mcp_config.json"
    mcp_path.write_text(
        '{"servers":{"demo":{"command":"python","args":["server.py","${MCP_TOKEN}"],"env":{"TOKEN":"${MCP_TOKEN}"},"timeout_seconds":3}}}',
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(
        env_path,
        "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\nMCP_TOKEN=secret\n",
    )

    config = load_config(tmp_path, env_path=env_path, mcp_path=mcp_path)

    server = config.mcp.servers["demo"]
    assert server.command == "python"
    assert server.args == ("server.py", "secret")
    assert server.env == {"TOKEN": "secret"}
    assert server.cwd == tmp_path.resolve()
    assert server.timeout_seconds == 3


def test_invalid_mcp_server_is_skipped_without_blocking_valid_server(tmp_path):
    mcp_path = tmp_path / "mcp_config.json"
    mcp_path.write_text(
        '{"servers":{"broken":{"transport":"unknown"},"valid":{"command":"python"}}}',
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")

    config = load_config(tmp_path, env_path=env_path, mcp_path=mcp_path)

    assert list(config.mcp.servers) == ["valid"]
    assert len(config.mcp.warnings) == 1
    assert "broken" in config.mcp.warnings[0]


def test_malformed_mcp_json_becomes_warning(tmp_path):
    mcp_path = tmp_path / "mcp_config.json"
    mcp_path.write_text("{broken", encoding="utf-8")
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")

    config = load_config(tmp_path, env_path=env_path, mcp_path=mcp_path)

    assert config.mcp.servers == {}
    assert len(config.mcp.warnings) == 1
    assert "已跳过全部 MCP" in config.mcp.warnings[0]


def test_load_config_reads_task_settings(tmp_path):
    (tmp_path / ".codex.json").write_text(
        '{"task":{"snapshot_retention_days":14,"undo_stack_size":20,"retry_limit":5}}',
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")

    config = load_config(tmp_path, env_path=env_path)

    assert config.task.snapshot_retention_days == 14
    assert config.task.undo_stack_size == 20
    assert config.task.retry_limit == 5


def test_goal_attempt_limit_defaults_and_accepts_workspace_override(tmp_path):
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")
    assert load_config(tmp_path, env_path=env_path).goal.max_attempts == 5
    (tmp_path / ".codex.json").write_text('{"goal":{"max_attempts":2}}', encoding="utf-8")
    assert load_config(tmp_path, env_path=env_path).goal.max_attempts == 2


def test_approval_policy_defaults_and_accepts_workspace_override(tmp_path):
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")
    assert load_config(tmp_path, env_path=env_path).approval.auto_approve_workspace_edits is True
    (tmp_path / ".codex.json").write_text(
        '{"approval":{"auto_approve_workspace_edits":false,"timeout_seconds":12}}', encoding="utf-8"
    )
    config = load_config(tmp_path, env_path=env_path)
    assert config.approval.auto_approve_workspace_edits is False
    assert config.approval.timeout_seconds == 12


@pytest.mark.parametrize("value", [0, -1, 1.5, "5", True])
def test_goal_attempt_limit_rejects_invalid_values(tmp_path, value):
    import json

    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")
    (tmp_path / ".codex.json").write_text(json.dumps({"goal": {"max_attempts": value}}), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="goal.max_attempts"):
        load_config(tmp_path, env_path=env_path)


def test_load_config_reads_file_thresholds_from_project_override(tmp_path):
    (tmp_path / ".codex.json").write_text(
        '{"file_read":{"direct_max_tokens":100,"medium_max_tokens":500}}',
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")

    config = load_config(tmp_path, env_path=env_path)

    assert config.file_read.direct_max_tokens == 100
    assert config.file_read.medium_max_tokens == 500


def test_load_config_reads_context_compression_settings(tmp_path):
    (tmp_path / ".codex.json").write_text(
        '{"context_compression":{"total_tokens":50000,"token_threshold":0.2,"keep_recent_turns":2}}',
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")

    config = load_config(tmp_path, env_path=env_path)

    assert config.context_compression.total_tokens == 50000
    assert config.context_compression.token_threshold == 0.2
    assert config.context_compression.trigger_tokens == 10000
    assert config.context_compression.keep_recent_turns == 2


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        ({"total_tokens": 0, "token_threshold": 0.2}, "total_tokens"),
        ({"total_tokens": 50000, "token_threshold": 0}, "token_threshold"),
        ({"total_tokens": 50000, "token_threshold": 1.1}, "token_threshold"),
        ({"total_tokens": 50000, "token_threshold": 12000}, "token_threshold"),
    ],
)
def test_context_compression_rejects_invalid_token_settings(tmp_path, settings, error):
    import json

    (tmp_path / ".codex.json").write_text(
        json.dumps({"context_compression": settings}),
        encoding="utf-8",
    )
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")

    with pytest.raises(ConfigurationError, match=error):
        load_config(tmp_path, env_path=env_path)


def test_system_prompt_only_comes_from_workspace_config(tmp_path, monkeypatch):
    global_config = tmp_path / "global.json"
    global_config.write_text('{"system_prompt":"global prompt"}', encoding="utf-8")
    (tmp_path / ".codex.json").write_text(
        '{"system_prompt":"workspace prompt"}', encoding="utf-8"
    )
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")
    monkeypatch.setattr("cdex.config.CONFIG_PATH", global_config)

    config = load_config(tmp_path, env_path=env_path)

    assert config.system_prompt == "workspace prompt"


def test_global_system_prompt_is_ignored_without_workspace_value(tmp_path, monkeypatch):
    global_config = tmp_path / "global.json"
    global_config.write_text('{"system_prompt":"global prompt"}', encoding="utf-8")
    (tmp_path / ".codex.json").write_text('{"system_prompt":""}', encoding="utf-8")
    env_path = tmp_path / ".env"
    write_env(env_path, "MODEL=test\nBAILIAN_API_KEY=key\nBAILIAN_BASE_URL=https://example.test/v1\n")
    monkeypatch.setattr("cdex.config.CONFIG_PATH", global_config)

    config = load_config(tmp_path, env_path=env_path)

    assert config.system_prompt is None


def test_ensure_project_config_creates_commented_json_template(tmp_path, monkeypatch):
    workspace_root = tmp_path / "user-state"
    monkeypatch.setattr("cdex.paths.WORKSPACE_ROOT", workspace_root)
    path = ensure_project_config(tmp_path)
    payload = __import__("json").loads(path.read_text(encoding="utf-8"))

    assert path.name == "config.json"
    assert workspace_root in path.parents
    assert payload["system_prompt"] == ""
    assert any("system_prompt" in line for line in payload["_comment"])


def test_ensure_project_config_migrates_legacy_workspace_config(tmp_path, monkeypatch):
    workspace_root = tmp_path / "user-state"
    monkeypatch.setattr("cdex.paths.WORKSPACE_ROOT", workspace_root)
    legacy = tmp_path / ".codex.json"
    legacy.write_text('{"system_prompt":"legacy prompt"}', encoding="utf-8")

    path = ensure_project_config(tmp_path)

    assert path != legacy
    assert path.read_text(encoding="utf-8") == legacy.read_text(encoding="utf-8")
    assert legacy.is_file()


