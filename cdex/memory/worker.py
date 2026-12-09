"""串行执行长期记忆提取和 Wiki 图谱构建任务。"""

from __future__ import annotations

import json
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

from cdex.memory.job_lock import acquire_job_lock, release_job_lock
from cdex.paths import MEMORY_ROOT

ROOT = Path(__file__).parent
PROJECT_ROOT = ROOT.parents[1]
NOTES_DIR = MEMORY_ROOT / "notes"
GRAPH_DIR = MEMORY_ROOT / "graph"
MAX_BUILD_BATCHES = 100
MAINTENANCE_INTERVAL_SECONDS = 60 * 60
MAINTENANCE_STATE_PATH = MEMORY_ROOT / "maintenance_state.json"


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    lock_descriptor = acquire_job_lock()
    if lock_descriptor is None:
        print("高频记忆 Worker 已在运行，本次跳过。")
        return 0
    try:
        try:
            _run(ROOT / "personalize_memory_prompt.py")
        except RuntimeError as error:
            print(f"个性化记忆提示词更新失败，继续使用上一版：{error}", file=sys.stderr)
        _run(ROOT / "generate_memory.py")
        if any(NOTES_DIR.glob("*.md")):
            for _ in range(MAX_BUILD_BATCHES):
                completed = _run(ROOT / "build_memory_wiki_graph.py", "--batch-size", "20")
                result = _parse_json(completed.stdout)
                if int(result.get("pending_count", 0)) <= 0:
                    break
            else:
                raise RuntimeError("Wiki 构建超过最大批次数，仍存在待处理 Notes")
        _run_maintenance_if_due()
    finally:
        release_job_lock(lock_descriptor)


def _run_maintenance_if_due() -> None:
    """距离上次维护至少一小时且记忆内容变化时执行维护。"""
    try:
        state = json.loads(MAINTENANCE_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        state = {}
    state = state if isinstance(state, dict) else {}
    last_run = float(state.get("last_run_at", 0))
    if time.time() - last_run < MAINTENANCE_INTERVAL_SECONDS:
        return
    fingerprint = _memory_fingerprint()
    if fingerprint == state.get("fingerprint"):
        return
    _run(ROOT / "audit_memory_graph.py")
    _run(ROOT / "merge_memory_graph.py")
    MAINTENANCE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = MAINTENANCE_STATE_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"last_run_at": time.time(), "fingerprint": _memory_fingerprint()}, indent=2),
        encoding="utf-8",
    )
    temporary.replace(MAINTENANCE_STATE_PATH)


def _memory_fingerprint() -> str | None:
    """按文件名和内容检测 Notes、Graph Markdown 的增删改。"""
    digest = hashlib.sha256()
    found = False
    for directory in (NOTES_DIR, GRAPH_DIR):
        for path in sorted(directory.glob("*.md")):
            found = True
            digest.update(directory.name.encode("utf-8"))
            digest.update(b"/")
            digest.update(path.name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest() if found else None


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

