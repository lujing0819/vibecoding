"""按消息阈值与时间间隔调度长期记忆后台任务。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from cdex.memory.middleware import DEFAULT_DATABASE_PATH
from cdex.paths import MEMORY_ROOT


DEFAULT_SCHEDULER_STATE = MEMORY_ROOT / "scheduler_state.json"
DEFAULT_WORKER_LOG = MEMORY_ROOT / "worker.log"


class MemoryScheduler:
    """在对话轮次结束后判断是否需要启动高频记忆后台任务。"""

    def __init__(
        self,
        database_path: str | Path = DEFAULT_DATABASE_PATH,
        *,
        state_path: str | Path = DEFAULT_SCHEDULER_STATE,
        log_path: str | Path = DEFAULT_WORKER_LOG,
        message_threshold: int = 10,
        interval_seconds: float = 15 * 60,
    ) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.database_path = Path(database_path)
        self.state_path = Path(state_path)
        self.log_path = Path(log_path)
        self.message_threshold = message_threshold
        self.interval_seconds = interval_seconds

    def notify(self) -> bool:
        """满足阈值时启动独立 Worker；返回本次是否触发。"""
        pending_count = self._pending_count()
        if pending_count <= 0:
            return False
        state = self._read_state()
        last_triggered_at = float(state.get("last_triggered_at", 0))
        interval_due = last_triggered_at > 0 and time.time() - last_triggered_at >= self.interval_seconds
        if pending_count < self.message_threshold and not interval_due:
            return False
        self._launch_worker()
        self._write_state({"last_triggered_at": time.time(), "pending_at_trigger": pending_count})
        return True

    def _pending_count(self) -> int:
        """实现 pending_count 对应的内部处理逻辑。"""
        if not self.database_path.exists():
            return 0
        memory_state = MEMORY_ROOT / "state.json"
        try:
            last_time = int(json.loads(memory_state.read_text(encoding="utf-8")).get("last_time_created", 0))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            last_time = 0
        with sqlite3.connect(self.database_path, timeout=5) as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM message WHERE time_created > ?",
                (last_time,),
            ).fetchone()
        return int(row[0]) if row else 0

    def _launch_worker(self) -> None:
        """实现 launch_worker 对应的内部处理逻辑。"""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = self.log_path.open("a", encoding="utf-8")
        kwargs: dict[str, Any] = {
            "cwd": Path(__file__).parents[2],
            "env": {**os.environ, "PYTHONIOENCODING": "utf-8"},
            "stdin": subprocess.DEVNULL,
            "stdout": log,
            "stderr": subprocess.STDOUT,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True
        try:
            subprocess.Popen(
                [sys.executable, "-m", "cdex.memory.worker"],
                **kwargs,
            )
        finally:
            log.close()

    def _read_state(self) -> dict[str, Any]:
        """读取、校验并返回目标内容。"""
        if not self.state_path.exists():
            return {}
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

    def _write_state(self, value: dict[str, Any]) -> None:
        """写入目标内容并维护相关状态。"""
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.state_path)

