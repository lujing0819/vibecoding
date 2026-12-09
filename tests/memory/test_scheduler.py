import os
import time

from cdex.memory import MemoryScheduler
from cdex.memory.job_lock import acquire_job_lock, job_is_running, release_job_lock


def test_scheduler_starts_after_each_completed_turn(tmp_path):
    scheduler = MemoryScheduler(
        log_path=tmp_path / "worker.log",
        lock_path=tmp_path / ".memory_jobs.lock",
    )
    launched = []
    scheduler._launch_worker = lambda: launched.append(True)

    assert scheduler.notify() is True
    assert scheduler.notify() is True
    assert launched == [True, True]


def test_scheduler_skips_running_memory_job(tmp_path):
    lock_path = tmp_path / ".memory_jobs.lock"
    scheduler = MemoryScheduler(
        log_path=tmp_path / "worker.log",
        lock_path=lock_path,
    )
    launched = []
    scheduler._launch_worker = lambda: launched.append(True)

    descriptor = acquire_job_lock(lock_path)
    assert descriptor is not None
    try:
        assert scheduler.notify() is False
        assert launched == []
    finally:
        release_job_lock(descriptor, lock_path)

    assert scheduler.notify() is True
    assert launched == [True]


def test_memory_jobs_share_process_lock(tmp_path):
    lock_path = tmp_path / ".memory_jobs.lock"
    descriptor = acquire_job_lock(lock_path)

    assert descriptor is not None
    assert acquire_job_lock(lock_path) is None

    release_job_lock(descriptor, lock_path)
    assert not lock_path.exists()


def test_memory_job_lock_waits_for_pid_write(tmp_path):
    lock_path = tmp_path / ".memory_jobs.lock"
    lock_path.touch()

    assert job_is_running(lock_path)
    assert acquire_job_lock(lock_path) is None

    old_time = time.time() - 10
    os.utime(lock_path, (old_time, old_time))
    descriptor = acquire_job_lock(lock_path)
    assert descriptor is not None
    release_job_lock(descriptor, lock_path)
