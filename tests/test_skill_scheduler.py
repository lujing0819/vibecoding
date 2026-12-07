import json

from cdex import skill_scheduler
from cdex.trace import submit_trace


def test_scheduler_respects_elapsed_interval_and_disable(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    state = tmp_path / "state.json"
    monkeypatch.setattr(skill_scheduler, "CONFIG_PATH", config)
    monkeypatch.setattr(skill_scheduler, "STATE_PATH", state)
    monkeypatch.setattr(skill_scheduler, "LOG_PATH", tmp_path / "worker.log")
    launches = []
    monkeypatch.setattr(skill_scheduler.subprocess, "Popen", lambda *args, **kwargs: launches.append(args))
    monkeypatch.setattr(skill_scheduler.time, "time", lambda: 1000)
    config.write_text(json.dumps({"create_skill": {"interval_seconds": 60}}), encoding="utf-8")

    assert skill_scheduler.schedule_create_skill() is True
    assert skill_scheduler.schedule_create_skill() is False
    assert len(launches) == 1
    assert json.loads(state.read_text(encoding="utf-8"))["last_started_at"] == 1000

    monkeypatch.setattr(skill_scheduler.time, "time", lambda: 1060)
    assert skill_scheduler.schedule_create_skill() is True
    config.write_text(json.dumps({"create_skill": {"interval_seconds": 0}}), encoding="utf-8")
    assert skill_scheduler.schedule_create_skill() is False
    assert len(launches) == 2


def test_trace_writer_only_schedules_for_default_trace_root(tmp_path, monkeypatch):
    launches = []
    monkeypatch.setattr("cdex.trace.schedule_create_skill", lambda: launches.append(True))
    monkeypatch.setattr("cdex.trace.TRACE_ROOT", tmp_path / "trace")

    submit_trace({"mode": "normal"}, tmp_path / "other").result(timeout=5)
    assert launches == []
    submit_trace({"mode": "normal"}).result(timeout=5)
    assert launches == [True]
