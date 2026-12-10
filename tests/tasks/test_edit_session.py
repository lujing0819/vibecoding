from cdex.tasks import EditSession


def test_rollback_restores_changed_files_and_deletes_created_files(tmp_path):
    (tmp_path / "one.txt").write_text("before", encoding="utf-8")
    session = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-1", "task-1", ["one.txt", "two.txt"])

    assert session.write_text("one.txt", "after")["status"] == "ok"
    assert session.write_text("two.txt", "new")["status"] == "ok"
    response = session.rollback("cancelled")

    assert response["status"] == "ok"
    assert response["detail"]["restored_count"] == 1
    assert response["detail"]["deleted_count"] == 1
    assert (tmp_path / "one.txt").read_text(encoding="utf-8") == "before"
    assert not (tmp_path / "two.txt").exists()


def test_write_detects_external_file_conflict(tmp_path):
    target = tmp_path / "one.txt"
    target.write_text("before", encoding="utf-8")
    session = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-1", "task-1", ["one.txt"])
    session.write_text("one.txt", "agent edit")
    target.write_text("user edit", encoding="utf-8")

    response = session.write_text("one.txt", "second agent edit")

    assert response["status"] == "failed"
    assert response["reason"] == "file_conflict"
    assert response["retryable"] is True
    assert target.read_text(encoding="utf-8") == "user edit"


def test_undo_restores_last_write(tmp_path):
    target = tmp_path / "one.txt"
    target.write_text("before", encoding="utf-8")
    session = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-1", "task-1", ["one.txt"])
    session.write_text("one.txt", "first")
    session.write_text("one.txt", "second")

    assert session.undo()["status"] == "ok"
    assert target.read_text(encoding="utf-8") == "first"


def test_paths_outside_project_and_unplanned_files_are_denied(tmp_path):
    session = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-1", "task-1", ["allowed.txt"])

    assert session.write_text("../outside.txt", "bad")["reason"] == "path_outside_project"
    assert session.write_text("other.txt", "bad")["reason"] == "file_not_in_plan"


def test_rollback_reports_external_side_effects(tmp_path):
    session = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-1", "task-1", ["one.txt"])
    session.record_external_command("npm install")
    session.write_text("one.txt", "new")

    response = session.rollback()

    assert response["detail"]["external_side_effects"] is True
    assert response["detail"]["external_commands"] == ["npm install"]


def test_delete_is_restored_and_rollback_preserves_external_edits(tmp_path):
    target = tmp_path / "one.txt"
    target.write_text("before", encoding="utf-8")
    session = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-1", "task-1", ["one.txt"])
    assert session.delete_file("one.txt")["status"] == "ok"
    assert not target.exists()
    assert session.rollback()["status"] == "ok"
    assert target.read_text(encoding="utf-8") == "before"

    second = EditSession(tmp_path, tmp_path / ".cdex/tasks/task-2", "task-2", ["one.txt"])
    second.write_text("one.txt", "agent")
    target.write_text("user", encoding="utf-8")
    assert second.rollback()["reason"] == "partial_rollback"
    assert target.read_text(encoding="utf-8") == "user"
