from langchain_core.messages import HumanMessage

from cdex.memory import ConversationDatabase, MemoryScheduler
from cdex.memory.job_lock import acquire_job_lock, release_job_lock


def add_messages(path, count):
    database = ConversationDatabase(path, session_id="ses_test")
    database.record_messages(
        [HumanMessage(content=f"message {index}", id=f"user-{index}") for index in range(count)],
        direction="llm_input",
    )


def test_scheduler_does_not_trigger_below_threshold(tmp_path):
    database_path = tmp_path / "memory.db"
    add_messages(database_path, 9)
    scheduler = MemoryScheduler(
        database_path,
        state_path=tmp_path / "scheduler.json",
        log_path=tmp_path / "worker.log",
        message_threshold=10,
    )
    launched = []
    scheduler._launch_worker = lambda: launched.append(True)

    assert scheduler.notify() is False
    assert launched == []


def test_scheduler_triggers_at_message_threshold(tmp_path):
    database_path = tmp_path / "memory.db"
    add_messages(database_path, 10)
    scheduler = MemoryScheduler(
        database_path,
        state_path=tmp_path / "scheduler.json",
        log_path=tmp_path / "worker.log",
        message_threshold=10,
    )
    launched = []
    scheduler._launch_worker = lambda: launched.append(True)

    assert scheduler.notify() is True
    assert launched == [True]
    assert (tmp_path / "scheduler.json").exists()


def test_memory_jobs_share_process_lock(tmp_path):
    lock_path = tmp_path / ".memory_jobs.lock"
    descriptor = acquire_job_lock(lock_path)

    assert descriptor is not None
    assert acquire_job_lock(lock_path) is None

    release_job_lock(descriptor, lock_path)
    assert not lock_path.exists()
