from pathlib import Path

from deepagents.backends.protocol import ExecuteResponse

from cdex.sandbox_backend import ProjectDockerBackend, ReviewFilesystemBackend
from cdex.approval import DenyApprovalProvider
from deepagents_docker import DockerError


def test_review_backend_can_read_but_cannot_change_workspace(tmp_path):
    document = tmp_path / "邮件规范.txt"
    document.write_text("邮件需要主题", encoding="utf-8")
    backend = ReviewFilesystemBackend(tmp_path)

    assert backend.read("/邮件规范.txt").file_data["content"] == "邮件需要主题"
    assert backend.write("/邮件规范.txt", "changed").error
    assert backend.edit("/邮件规范.txt", "主题", "正文").error
    assert backend.delete("/邮件规范.txt").error
    assert document.read_text(encoding="utf-8") == "邮件需要主题"


def test_review_backend_resolves_shared_paths_to_workspace(tmp_path):
    document = tmp_path / "邮件规范.txt"
    document.write_text("邮件需要主题", encoding="utf-8")
    backend = ReviewFilesystemBackend(tmp_path)

    assert backend.read("/shared/邮件规范.txt").file_data["content"] == "邮件需要主题"
    assert backend.read("/shared/./邮件规范.txt").file_data["content"] == "邮件需要主题"
    assert backend.read("/shared/missing.txt").error == "File '/missing.txt' not found"
    assert not (tmp_path / "shared").exists()


class FakeDocker:
    id = "fake-docker"

    def __init__(self):
        self.commands = []
        self.closed = False

    def execute(self, command, *, timeout=None):
        self.commands.append((command, timeout))
        return ExecuteResponse(output="ok", exit_code=0, truncated=False)

    def close(self):
        self.closed = True


def test_noninteractive_policy_denies_command_delete_and_optional_edits(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    target = project / "note.txt"
    target.write_text("original", encoding="utf-8")
    backend = ProjectDockerBackend(
        project, docker=FakeDocker(), approval_provider=DenyApprovalProvider(),
        auto_approve_workspace_edits=False,
    )

    assert backend.write("/new.txt", "content").error
    assert backend.delete("/note.txt").error
    assert backend.execute("pytest").exit_code == 126
    assert target.is_file()


def test_falls_back_to_wsl_when_docker_is_unavailable(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    fallback = FakeDocker()

    def unavailable_docker(**kwargs):
        raise DockerError("daemon unavailable")

    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    monkeypatch.setattr("cdex.sandbox_backend.DockerSandbox", unavailable_docker)
    monkeypatch.setattr("cdex.sandbox_backend.WslSandbox", lambda **kwargs: fallback)

    backend = ProjectDockerBackend(project)
    backend.execute("echo ok")

    assert backend.id == "fake-docker"
    assert fallback.commands == [("echo ok", None)]


def test_only_command_files_are_staged_before_execute(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    docker = FakeDocker()
    backend = ProjectDockerBackend(project, docker=docker)

    backend.write("/app.py", "print('hello')")

    assert (project / "app.py").read_text(encoding="utf-8") == "print('hello')"
    assert not (sandbox / "app.py").exists()

    response = backend.execute("python app.py", timeout=5)

    assert response.exit_code == 0
    assert (sandbox / "app.py").read_text(encoding="utf-8") == "print('hello')"
    assert docker.commands == [("python app.py", 5)]


def test_unmentioned_project_files_and_directories_are_not_staged(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    sandbox.mkdir(parents=True)
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    (project / ".env").write_text("SECRET=value", encoding="utf-8")
    (project / "private.pem").write_text("secret", encoding="utf-8")
    (project / "main.py").write_text("print(1)", encoding="utf-8")
    (sandbox / "old.txt").write_text("old", encoding="utf-8")
    (project / "tests").mkdir()
    (project / "tests" / "test_main.py").write_text("pass", encoding="utf-8")
    backend = ProjectDockerBackend(project, docker=FakeDocker())

    staged = backend.stage_command_files("python main.py --config .env tests")

    assert staged == ("main.py",)
    assert (sandbox / "main.py").exists()
    assert not (sandbox / ".env").exists()
    assert not (sandbox / "private.pem").exists()
    assert not (sandbox / "old.txt").exists()
    assert not (sandbox / "tests").exists()


def test_file_tools_reject_container_shared_paths(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    backend = ProjectDockerBackend(project, docker=FakeDocker())

    response = backend.write("/shared/output.txt", "bad")

    assert response.error is not None
    assert not (project / "shared").exists()


def test_inline_python_import_stages_only_imported_project_module(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    (project / "quicksort.py").write_text("VALUE = 1", encoding="utf-8")
    (project / "unrelated.py").write_text("SECRET = 2", encoding="utf-8")
    backend = ProjectDockerBackend(project, docker=FakeDocker())

    staged = backend.stage_command_files(
        "python -c \"import quicksort; print(quicksort.VALUE)\""
    )

    assert staged == ("quicksort.py",)
    assert (sandbox / "quicksort.py").exists()
    assert not (sandbox / "unrelated.py").exists()


def test_execute_normalizes_shared_absolute_file_path(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    (project / "quicksort.py").write_text("print('ok')", encoding="utf-8")
    docker = FakeDocker()
    backend = ProjectDockerBackend(project, docker=docker)

    backend.execute("python /shared/./quicksort.py")

    assert (sandbox / "quicksort.py").read_text(encoding="utf-8") == "print('ok')"
    assert docker.commands == [("python quicksort.py", None)]


def test_execute_rejects_workspace_container_path(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    backend = ProjectDockerBackend(project, docker=FakeDocker())

    try:
        backend.execute("cd /workspace")
    except ValueError as error:
        assert "不存在 /workspace" in str(error)
    else:
        raise AssertionError("/workspace 应被拒绝")


def test_execute_preserves_shell_operators_while_normalizing_shared_path(tmp_path, monkeypatch):
    project = tmp_path / "project"
    sandbox = project / "cdex" / "sandbox"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", sandbox)
    (project / "app.py").write_text("print('ok')", encoding="utf-8")
    docker = FakeDocker()
    backend = ProjectDockerBackend(project, docker=docker)

    backend.execute("python /shared/app.py && echo done")

    assert docker.commands == [("python app.py && echo done", None)]


def test_task_tracks_edit_delete_and_upload(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", tmp_path / "sandbox")
    (project / "edit.txt").write_text("before", encoding="utf-8")
    (project / "delete.txt").write_text("remove", encoding="utf-8")
    backend = ProjectDockerBackend(project, docker=FakeDocker())
    backend.begin_task("修改项目文件", "session-edit")

    assert backend.edit("/edit.txt", "before", "after").error is None
    assert backend.delete("/delete.txt").error is None
    assert backend.upload_files([("/upload.bin", b"data")])[0].error is None
    assert backend.finish_task(success=True)["status"] == "ok"
    assert backend.last_task_manager.record.changed_files == ["edit.txt", "delete.txt", "upload.bin"]
    assert (project / "edit.txt").read_text(encoding="utf-8") == "after"
    assert not (project / "delete.txt").exists()
    assert (project / "upload.bin").read_bytes() == b"data"


def test_task_cancel_restores_deletion_and_created_file(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr("cdex.sandbox_backend.SANDBOX_ROOT", tmp_path / "sandbox")
    (project / "old.txt").write_text("original", encoding="utf-8")
    backend = ProjectDockerBackend(project, docker=FakeDocker())
    backend.begin_task("尝试修改", "session-cancel")

    assert backend.delete("/old.txt").error is None
    assert backend.write("/new.txt", "new").error is None
    assert backend.finish_task(success=False)["status"] == "ok"
    assert (project / "old.txt").read_text(encoding="utf-8") == "original"
    assert not (project / "new.txt").exists()
