"""读取 ~/.cdex/.env 并安全补充记忆任务所需环境变量。"""

from __future__ import annotations

import os
from pathlib import Path

from cdex.paths import ENV_PATH


def load_memory_env(path: str | Path = ENV_PATH) -> Path:
    """将 ~/.cdex/.env 加载到当前进程环境，并返回实际读取路径。"""
    env_path = Path(path)
    if not env_path.is_file():
        raise FileNotFoundError(f"记忆模块找不到环境配置文件: {env_path}")
    for line_number, raw_line in enumerate(
        env_path.read_text(encoding="utf-8-sig").splitlines(),
        start=1,
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ValueError(f"{env_path}:{line_number} 不是有效的 KEY=VALUE 配置")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key, value)
    return env_path

