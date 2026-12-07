"""在独立进程中执行技能提炼，避免占用 Agent 响应路径。"""

from cdex.create_skill import main as create_skill_main
from cdex.memory.job_lock import acquire_job_lock, release_job_lock
from cdex.paths import USER_DATA_ROOT


LOCK_PATH = USER_DATA_ROOT / ".create_skill.lock"


def main() -> int:
    descriptor = acquire_job_lock(LOCK_PATH)
    if descriptor is None:
        return 0
    try:
        return create_skill_main()
    finally:
        release_job_lock(descriptor, LOCK_PATH)


if __name__ == "__main__":
    raise SystemExit(main())
