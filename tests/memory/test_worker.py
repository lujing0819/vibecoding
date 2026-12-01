import subprocess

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
