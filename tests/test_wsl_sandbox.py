import subprocess

from cdex.wsl_sandbox import WslSandbox


def test_wsl_sandbox_uses_bubblewrap_without_network(tmp_path, monkeypatch):
    calls = []

    def fake_run(arguments, **kwargs):
        calls.append((arguments, kwargs))
        if "uname" in arguments:
            return subprocess.CompletedProcess(arguments, 0, "microsoft-standard-WSL2", "")
        if "wslpath" in arguments:
            return subprocess.CompletedProcess(arguments, 0, "/mnt/c/sandbox\n", "")
        if "command -v bwrap" in arguments:
            return subprocess.CompletedProcess(arguments, 0, "/usr/bin/bwrap\n", "")
        return subprocess.CompletedProcess(arguments, 0, b"ok\n", b"")

    monkeypatch.setattr("cdex.wsl_sandbox.subprocess.run", fake_run)

    sandbox = WslSandbox(tmp_path)
    response = sandbox.execute("python3 app.py", timeout=9)

    command, options = calls[-1]
    assert response.output == "ok\n"
    assert response.exit_code == 0
    assert "bwrap" in command
    assert "--unshare-all" in command
    assert "--share-net" not in command
    assert command[command.index("--bind") + 1] == "/mnt/c/sandbox"
    assert command[-1] == "python3 app.py"
    assert options["timeout"] == 9
