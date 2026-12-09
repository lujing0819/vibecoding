import json
import sqlite3
from types import SimpleNamespace

from langchain.agents.middleware.types import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from cdex.memory import ConversationDatabase, ConversationRecordingMiddleware


def rows(path):
    with sqlite3.connect(path) as connection:
        return connection.execute(
            """
            SELECT json_extract(m.data, '$.role'), json_extract(p.data, '$.text'), m.time_created
            FROM message m JOIN part p ON p.message_id = m.id
            ORDER BY m.time_created, p.time_created
            """
        ).fetchall()


def test_database_uses_generate_memory_schema(tmp_path):
    path = tmp_path / "memory" / "memory.db"
    database = ConversationDatabase(path, session_id="ses_test")

    database.record_messages(
        [
            SystemMessage(content="not persisted"),
            HumanMessage(content="question", id="user-1"),
            ToolMessage(content="tool result", tool_call_id="call-1", id="tool-1"),
        ],
        direction="llm_input",
    )
    database.record_messages([AIMessage(content="answer", id="ai-1")], direction="llm_output")

    assert [(role, text) for role, text, _ in rows(path)] == [
        ("user", "question"),
        ("tool", "tool result"),
        ("assistant", "answer"),
    ]


def test_repeated_model_history_is_not_inserted_twice(tmp_path):
    path = tmp_path / "memory.db"
    database = ConversationDatabase(path, session_id="ses_test")
    message = HumanMessage(content="same history", id="user-1")

    database.record_messages([message], direction="llm_input")
    database.record_messages([message], direction="llm_input")

    assert len(rows(path)) == 1


def test_model_output_reused_as_input_is_not_inserted_twice(tmp_path):
    path = tmp_path / "memory.db"
    database = ConversationDatabase(path, session_id="ses_test")
    message = AIMessage(content="answer history", id="ai-1")

    database.record_messages([message], direction="llm_output")
    database.record_messages([message], direction="llm_input")

    assert len(rows(path)) == 1


def test_middleware_records_request_and_response(tmp_path):
    path = tmp_path / "memory.db"
    middleware = ConversationRecordingMiddleware(
        ConversationDatabase(path, session_id="ses_test")
    )
    request = SimpleNamespace(messages=[HumanMessage(content="hello", id="user-1")])

    response = middleware.wrap_model_call(
        request,
        lambda _: ModelResponse(result=[AIMessage(content="world", id="ai-1")]),
    )

    assert response.result[0].content == "world"
    assert [(role, text) for role, text, _ in rows(path)] == [
        ("user", "hello"),
        ("assistant", "world"),
    ]


def test_database_records_completed_turns(tmp_path):
    path = tmp_path / "memory.db"
    database = ConversationDatabase(path, session_id="ses_test")
    database.record_completed_turn("question", "answer")

    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT question, answer FROM completed_turn"
        ).fetchone() == ("question", "answer")
