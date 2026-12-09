"""每轮完整对话后调度长期记忆后台任务。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from cdex.memory.job_lock import DEFAULT_JOB_LOCK, job_is_running
from cdex.paths import MEMORY_ROOT


DEFAULT_WORKER_LOG = MEMORY_ROOT / "worker.log"


class MemoryScheduler:
    """在对话轮次结束后启动空闲的记忆后台任务。"""

    def __init__(
        self,
        *,
        log_path: str | Path = DEFAULT_WORKER_LOG,
        lock_path: str | Path = DEFAULT_JOB_LOCK,
    ) -> None:
        """设置 Worker 日志和跨进程锁路径。"""
        self.log_path = Path(log_path)
        self.lock_path = Path(lock_path)

    def notify(self) -> bool:
        """没有记忆任务运行时启动 Worker；返回本次是否启动。"""
        if job_is_running(self.lock_path):
            return False
        self._launch_worker()
        return True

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

