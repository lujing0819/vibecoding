"""Persist completed Agent traces without doing file I/O in the request path."""

from __future__ import annotations

import json
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.messages import BaseMessage

from cdex.paths import TRACE_ROOT
from cdex.skill_scheduler import schedule_create_skill


_logger = logging.getLogger(__name__)
_writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cdex-trace")


def submit_trace(trace: dict[str, Any], root: Path | None = None) -> Future[Path]:
    """Queue one complete trace; the worker serializes and writes it."""
    target_root = root or TRACE_ROOT
    return _writer.submit(_write_trace, target_root, trace)


def _write_trace(root: Path, trace: dict[str, Any]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}-{uuid4().hex}.json"
    temporary = target.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(trace, ensure_ascii=False, indent=2, default=_json_value), encoding="utf-8")
        temporary.replace(target)
        if root == TRACE_ROOT:
            schedule_create_skill()
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target


def log_trace_failure(future: Future[Path]) -> None:
    if error := future.exception():
        _logger.error("Failed to persist Agent trace: %s", error)


def _json_value(value: Any) -> Any:
    if isinstance(value, BaseMessage):
        return value.model_dump(mode="json", exclude_none=True)
    return str(value)


def trace_messages(messages: list[BaseMessage], user_message_id: str) -> list[BaseMessage]:
    """Keep only messages created for this turn, excluding prior conversation."""
    start = next((index for index, message in enumerate(messages) if message.id == user_message_id), None)
    current = messages[start:] if start is not None else messages
    return list(current)
