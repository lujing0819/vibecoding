"""实现 cdex 的 memory/maintenance.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from cdex.memory.job_lock import acquire_job_lock, release_job_lock

ROOT = Path(__file__).parent
PROJECT_ROOT = ROOT.parents[1]


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    parser = argparse.ArgumentParser(description="低频记忆核验与重复 Wiki 合并")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="正式修正和合并；默认仅 dry-run 预览",
    )
    args = parser.parse_args()
    lock_descriptor = acquire_job_lock()
    if lock_descriptor is None:
        raise SystemExit("另一个记忆生成或维护任务正在运行，请稍后重试")
    try:
        mode = [] if args.apply else ["--dry-run"]
        _run(ROOT / "audit_memory_graph.py", *mode)
        _run(ROOT / "merge_memory_graph.py", *mode)
        return 0
    finally:
        release_job_lock(lock_descriptor)


def _run(script: Path, *arguments: str) -> None:
    """实现 run 对应的内部处理逻辑。"""
    completed = subprocess.run(
        [sys.executable, "-m", f"cdex.memory.{script.stem}", *arguments],
        cwd=PROJECT_ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(f"{script.name} 执行失败，退出码 {completed.returncode}")


if __name__ == "__main__":
    raise SystemExit(main())
