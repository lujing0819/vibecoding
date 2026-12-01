"""串行执行长期记忆提取和 Wiki 图谱构建任务。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from cdex.memory.job_lock import acquire_job_lock, release_job_lock
from cdex.paths import MEMORY_ROOT

ROOT = Path(__file__).parent
PROJECT_ROOT = ROOT.parents[1]
NOTES_DIR = MEMORY_ROOT / "notes"
MAX_BUILD_BATCHES = 100


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    lock_descriptor = acquire_job_lock()
    if lock_descriptor is None:
        print("高频记忆 Worker 已在运行，本次跳过。")
        return 0
    try:
        _run(ROOT / "generate_memory.py")
        if not any(NOTES_DIR.glob("*.md")):
            return 0
        for _ in range(MAX_BUILD_BATCHES):
            completed = _run(ROOT / "build_memory_wiki_graph.py", "--batch-size", "20")
            result = _parse_json(completed.stdout)
            if int(result.get("pending_count", 0)) <= 0:
                return 0
        raise RuntimeError("Wiki 构建超过最大批次数，仍存在待处理 Notes")
    finally:
        release_job_lock(lock_descriptor)


def _run(script: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """实现 run 对应的内部处理逻辑。"""
    completed = subprocess.run(
        [sys.executable, "-m", f"cdex.memory.{script.stem}", *arguments],
        cwd=PROJECT_ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, file=sys.stderr, end="")
    if completed.returncode != 0:
        raise RuntimeError(f"{script.name} 执行失败，退出码 {completed.returncode}")
    return completed


def _parse_json(output: str) -> dict:
    """解析输入并返回结构化结果。"""
    try:
        value = json.loads(output)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


if __name__ == "__main__":
    raise SystemExit(main())

