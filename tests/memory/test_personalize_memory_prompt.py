import json
import sqlite3

from cdex.memory import personalize_memory_prompt as prompt


def _database(path, count):
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE completed_turn (id INTEGER PRIMARY KEY, session_id TEXT, question TEXT, answer TEXT, time_created INTEGER)"
        )
        connection.executemany(
            "INSERT INTO completed_turn VALUES (?, 'session', ?, ?, ?)",
            [(index, f"question {index}", f"answer {index}", index) for index in range(1, count + 1)],
        )


def test_personalized_prompt_updates_after_ten_turns(monkeypatch, tmp_path):
    database = tmp_path / "memory.db"
    _database(database, 10)
    prompt_path = tmp_path / "personalized.md"
    state_path = tmp_path / "state.json"
    prompt_path.write_text("previous", encoding="utf-8")
    monkeypatch.setattr(prompt, "MEMORY_DATABASE_PATH", database)
    monkeypatch.setattr(prompt, "PERSONALIZED_MEMORY_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(prompt, "PERSONALIZED_MEMORY_STATE_PATH", state_path)

    class FakeResponse:
        content = "近期偏好应在多轮重复时提高权重。"

    class FakeModel:
        def invoke(self, instruction):
            assert "question 1" in instruction
            assert "question 10" in instruction
            return FakeResponse()

    monkeypatch.setattr(prompt, "load_memory_env", lambda: None)
    monkeypatch.setenv("BAILIAN_API_KEY", "key")
    monkeypatch.setenv("MODEL", "model")
    monkeypatch.setattr(prompt, "ChatOpenAI", lambda **kwargs: FakeModel())

    assert prompt.main() == 0
    assert "提高权重" in prompt_path.read_text(encoding="utf-8")
    assert json.loads(state_path.read_text(encoding="utf-8"))["last_turn_id"] == 10


def test_personalized_prompt_waits_until_ten_turns(monkeypatch, tmp_path):
    database = tmp_path / "memory.db"
    _database(database, 9)
    prompt_path = tmp_path / "personalized.md"
    state_path = tmp_path / "state.json"
    monkeypatch.setattr(prompt, "MEMORY_DATABASE_PATH", database)
    monkeypatch.setattr(prompt, "PERSONALIZED_MEMORY_PROMPT_PATH", prompt_path)
    monkeypatch.setattr(prompt, "PERSONALIZED_MEMORY_STATE_PATH", state_path)

    assert prompt.main() == 0
    assert prompt_path.exists()
    assert not state_path.exists()
