"""使用进程锁避免多个长期记忆任务并发修改同一数据。"""

from __future__ import annotations

import os
import time
from pathlib import Path

from cdex.paths import MEMORY_ROOT


DEFAULT_JOB_LOCK = MEMORY_ROOT / ".memory_jobs.lock"


def job_is_running(path: Path = DEFAULT_JOB_LOCK) -> bool:
    """检查是否已有记忆任务持有进程锁。"""
    return _owner_is_running(path)


def acquire_job_lock(path: Path = DEFAULT_JOB_LOCK) -> int | None:
    """实现 acquire_job_lock 对应的内部处理逻辑。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(descriptor, str(os.getpid()).encode("ascii"))
            return descriptor
        except FileExistsError:
            if _owner_is_running(path):
                return None
            path.unlink(missing_ok=True)
    return None


def release_job_lock(descriptor: int, path: Path = DEFAULT_JOB_LOCK) -> None:
    """实现 release_job_lock 对应的内部处理逻辑。"""
    os.close(descriptor)
    path.unlink(missing_ok=True)


def _owner_is_running(path: Path) -> bool:
    """实现 owner_is_running 对应的内部处理逻辑。"""
    try:
        process_id = int(path.read_text(encoding="ascii"))
        os.kill(process_id, 0)
    except ValueError:
        try:
            return time.time() - path.stat().st_mtime < 5
        except OSError:
            return False
    except OSError:
        return False
    return True

