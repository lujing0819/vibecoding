import os

import pytest

from cdex.memory.environment import ENV_PATH, load_memory_env


def test_default_memory_env_points_to_user_cdex_env():
    assert ENV_PATH.name == ".env"
    assert ENV_PATH.parent.name == ".cdex"
    assert ENV_PATH == ENV_PATH.home() / ".cdex" / ".env"


def test_load_memory_env_parses_quotes_and_preserves_process_override(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text('MODEL="file-model"\nBAILIAN_API_KEY=file-key\n', encoding="utf-8")
    monkeypatch.setenv("MODEL", "process-model")
    monkeypatch.delenv("BAILIAN_API_KEY", raising=False)

    loaded = load_memory_env(env_path)

    assert loaded == env_path
    assert os.environ["MODEL"] == "process-model"
    assert os.environ["BAILIAN_API_KEY"] == "file-key"


def test_load_memory_env_reports_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="找不到环境配置文件"):
        load_memory_env(tmp_path / ".env")
