"""持久化模型可见消息，并提供模型调用记录中间件。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from cdex.paths import MEMORY_DATABASE_PATH


DEFAULT_DATABASE_PATH = MEMORY_DATABASE_PATH


class ConversationDatabase:
    """Append model-visible text to the schema consumed by generate_memory.py."""

    def __init__(self, path: str | Path = DEFAULT_DATABASE_PATH, *, session_id: str) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.path = Path(path)
        self.session_id = session_id
        self._lock = threading.Lock()
        self._initialize()

    def record_messages(self, messages: Iterable[BaseMessage], *, direction: str) -> None:
        """实现 record_messages 对应的内部处理逻辑。"""
        rows = []
        for message in messages:
            role = _role(message)
            if role is None:
                continue
            text = _text(message)
            if not text:
                continue
            identity = message.id or f"object:{id(message)}"
            fingerprint = hashlib.sha256(
                f"{self.session_id}\0{role}\0{identity}\0{text}".encode("utf-8")
            ).hexdigest()
            rows.append((fingerprint, role, text, direction, message.id))
        if not rows:
            return

        with self._lock, self._connect() as connection:
            next_time = max(
                int(time.time_ns() // 1_000_000),
                int(connection.execute("SELECT COALESCE(MAX(time_created), 0) + 1 FROM message").fetchone()[0]),
            )
            for fingerprint, role, text, origin, source_id in rows:
                inserted = connection.execute(
                    "INSERT OR IGNORE INTO cdex_ingested_message(fingerprint) VALUES (?)",
                    (fingerprint,),
                )
                if inserted.rowcount == 0:
                    continue
                message_id = f"msg_cdex_{uuid4().hex}"
                part_id = f"prt_cdex_{uuid4().hex}"
                message_data = json.dumps(
                    {"role": role, "source": "cdex", "direction": origin, "langchain_id": source_id},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                part_data = json.dumps(
                    {"type": "text", "text": text},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                connection.execute(
                    "INSERT INTO message(id, session_id, time_created, time_updated, data) VALUES (?, ?, ?, ?, ?)",
                    (message_id, self.session_id, next_time, next_time, message_data),
                )
                connection.execute(
                    "INSERT INTO part(id, message_id, session_id, time_created, time_updated, data) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (part_id, message_id, self.session_id, next_time, next_time, part_data),
                )
                next_time += 1

    def record_completed_turn(self, question: str, answer: str) -> None:
        """只在 Agent 完成一轮输出后保存问答，供个性化提示词计数。"""
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO completed_turn(session_id, question, answer, time_created) VALUES (?, ?, ?, ?)",
                (self.session_id, question, answer, int(time.time_ns() // 1_000_000)),
            )

    def _initialize(self) -> None:
        """实现 initialize 对应的内部处理逻辑。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS message (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    time_created INTEGER NOT NULL,
                    time_updated INTEGER NOT NULL,
                    data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS part (
                    id TEXT PRIMARY KEY,
                    message_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    time_created INTEGER NOT NULL,
                    time_updated INTEGER NOT NULL,
                    data TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS cdex_part_message_id_idx ON part(message_id);
                CREATE TABLE IF NOT EXISTS cdex_ingested_message (
                    fingerprint TEXT PRIMARY KEY
                );
                CREATE TABLE IF NOT EXISTS completed_turn (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    time_created INTEGER NOT NULL
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        """实现 connect 对应的内部处理逻辑。"""
        connection = sqlite3.connect(self.path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection


class ConversationRecordingMiddleware(AgentMiddleware):
    """Record model inputs and outputs without changing either payload."""

    def __init__(self, database: ConversationDatabase) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.database = database

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        """实现 wrap_model_call 对应的内部处理逻辑。"""
        self.database.record_messages(request.messages, direction="llm_input")
        response = handler(request)
        self.database.record_messages(response.result, direction="llm_output")
        return response

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        """实现 awrap_model_call 对应的内部处理逻辑。"""
        self.database.record_messages(request.messages, direction="llm_input")
        response = await handler(request)
        self.database.record_messages(response.result, direction="llm_output")
        return response


def _role(message: BaseMessage) -> str | None:
    """实现 role 对应的内部处理逻辑。"""
    if isinstance(message, HumanMessage):
        return "user"
    if isinstance(message, ToolMessage):
        return "tool"
    if isinstance(message, AIMessage):
        return "assistant"
    return None


def _text(message: BaseMessage) -> str:
    """实现 text 对应的内部处理逻辑。"""
    if isinstance(message.content, str):
        return message.content.strip()
    blocks = []
    for item in message.content:
        if isinstance(item, str):
            blocks.append(item)
        elif isinstance(item, dict) and item.get("type") in {"text", "output_text"}:
            blocks.append(str(item.get("text", "")))
    return "\n".join(part for part in blocks if part).strip()

