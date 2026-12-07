"""按用户配置的间隔在后台提炼已完成的 Agent trace。"""

from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from cdex.paths import CONFIG_PATH, USER_DATA_ROOT


STATE_PATH = USER_DATA_ROOT / "create_skill_scheduler.json"
LOG_PATH = USER_DATA_ROOT / "create_skill.log"
DEFAULT_INTERVAL_SECONDS = 24 * 60 * 60
_logger = logging.getLogger(__name__)


def _interval_seconds() -> float:
    if not CONFIG_PATH.is_file():
        return DEFAULT_INTERVAL_SECONDS
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    config = data.get("create_skill", {})
    if not isinstance(config, dict):
        raise ValueError("create_skill 配置必须是对象")
    interval = config.get("interval_seconds", DEFAULT_INTERVAL_SECONDS)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not math.isfinite(interval) or interval < 0:
        raise ValueError("create_skill.interval_seconds 必须是非负数")
    return float(interval)


def schedule_create_skill() -> bool:
    """在 trace 写入线程中检查间隔；启动子进程后立即返回。"""
    try:
        interval = _interval_seconds()
        if interval == 0:
            return False
        now = time.time()
        if STATE_PATH.is_file():
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if now - float(state.get("last_started_at", 0)) < interval:
                return False
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as log:
            kwargs: dict[str, Any] = {
                "stdin": subprocess.DEVNULL,
                "stdout": log,
                "stderr": subprocess.STDOUT,
                "env": {**os.environ, "PYTHONIOENCODING": "utf-8"},
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen([sys.executable, "-m", "cdex.skill_worker"], **kwargs)
        temporary = STATE_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps({"last_started_at": now}), encoding="utf-8")
        temporary.replace(STATE_PATH)
        return True
    except (OSError, ValueError, TypeError, KeyError) as error:
        _logger.warning("Failed to schedule skill creation: %s", error)
        return False
