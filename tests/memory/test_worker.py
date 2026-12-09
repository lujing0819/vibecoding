import json
import subprocess

import pytest

from cdex.memory import worker


def test_worker_runs_memory_scripts_as_package_modules(monkeypatch):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["cwd"] = kwargs["cwd"]
        return subprocess.CompletedProcess(command, 0, stdout="{}", stderr="")

    monkeypatch.setattr(worker.subprocess, "run", fake_run)

    worker._run(worker.ROOT / "generate_memory.py")

    assert captured["command"][1:3] == ["-m", "cdex.memory.generate_memory"]
    assert captured["cwd"] == worker.PROJECT_ROOT


def test_worker_runs_hourly_maintenance_in_order(monkeypatch, tmp_path):
    calls = []

    def fake_run(script, *arguments):
        calls.append(script.name)
        return subprocess.CompletedProcess([], 0, stdout="{}", stderr="")

    state_path = tmp_path / "maintenance_state.json"
    notes_dir = tmp_path / "notes"
    notes_dir.mkdir()
    (notes_dir / "item.md").write_text("first", encoding="utf-8")
    monkeypatch.setattr(worker, "NOTES_DIR", notes_dir)
    monkeypatch.setattr(worker, "GRAPH_DIR", tmp_path / "graph")
    monkeypatch.setattr(worker, "MAINTENANCE_STATE_PATH", state_path)
    monkeypatch.setattr(worker, "_run", fake_run)
    monkeypatch.setattr(worker.time, "time", lambda: 7200)

    worker._run_maintenance_if_due()

    assert calls == ["audit_memory_graph.py", "merge_memory_graph.py"]
    assert json.loads(state_path.read_text(encoding="utf-8"))["last_run_at"] == 7200
    assert json.loads(state_path.read_text(encoding="utf-8"))["fingerprint"] == worker._memory_fingerprint()


def test_worker_skips_maintenance_within_one_hour(monkeypatch, tmp_path):
    calls = []
    state_path = tmp_path / "maintenance_state.json"
    state_path.write_text(json.dumps({"last_run_at": 3600}), encoding="utf-8")
    monkeypatch.setattr(worker, "MAINTENANCE_STATE_PATH", state_path)
    monkeypatch.setattr(worker, "_run", lambda script, *arguments: calls.append(script.name))
    monkeypatch.setattr(worker.time, "time", lambda: 7200 - 1)

    worker._run_maintenance_if_due()

    assert calls == []


def test_worker_skips_maintenance_when_notes_and_graph_unchanged(monkeypatch, tmp_path):
    notes_dir = tmp_path / "notes"
    graph_dir = tmp_path / "graph"
    notes_dir.mkdir()
    graph_dir.mkdir()
    (notes_dir / "item.md").write_text("first", encoding="utf-8")
    (graph_dir / "topic.md").write_text("summary", encoding="utf-8")
    state_path = tmp_path / "maintenance_state.json"
    monkeypatch.setattr(worker, "NOTES_DIR", notes_dir)
    monkeypatch.setattr(worker, "GRAPH_DIR", graph_dir)
    monkeypatch.setattr(worker, "MAINTENANCE_STATE_PATH", state_path)
    monkeypatch.setattr(worker.time, "time", lambda: 7200)
    state_path.write_text(
        json.dumps({"last_run_at": 3600, "fingerprint": worker._memory_fingerprint()}),
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(worker, "_run", lambda script, *arguments: calls.append(script.name))

    worker._run_maintenance_if_due()
    assert calls == []

    (notes_dir / "item.md").write_text("changed", encoding="utf-8")
    worker._run_maintenance_if_due()
    assert calls == ["audit_memory_graph.py", "merge_memory_graph.py"]

    (graph_dir / "topic.md").write_text("updated", encoding="utf-8")
    monkeypatch.setattr(worker.time, "time", lambda: 10800)
    worker._run_maintenance_if_due()
    assert calls == [
        "audit_memory_graph.py", "merge_memory_graph.py",
        "audit_memory_graph.py", "merge_memory_graph.py",
    ]


def test_worker_does_not_record_failed_maintenance(monkeypatch, tmp_path):
    notes_dir = tmp_path / "notes"
    notes_dir.mkdir()
    (notes_dir / "item.md").write_text("first", encoding="utf-8")
    state_path = tmp_path / "maintenance_state.json"
    monkeypatch.setattr(worker, "NOTES_DIR", notes_dir)
    monkeypatch.setattr(worker, "GRAPH_DIR", tmp_path / "graph")
    monkeypatch.setattr(worker, "MAINTENANCE_STATE_PATH", state_path)

    def fail_merge(script, *arguments):
        if script.name == "merge_memory_graph.py":
            raise RuntimeError("merge failed")

    monkeypatch.setattr(worker, "_run", fail_merge)

    with pytest.raises(RuntimeError, match="merge failed"):
        worker._run_maintenance_if_due()

    assert not state_path.exists()
