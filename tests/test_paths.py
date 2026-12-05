from cdex.paths import SANDBOX_ROOT, USER_DATA_ROOT, workspace_data_root


def test_sandbox_root_lives_under_user_data_root():
    assert SANDBOX_ROOT == USER_DATA_ROOT / "sandbox"


def test_workspace_data_root_distinguishes_same_named_workspaces(tmp_path, monkeypatch):
    workspace_root = tmp_path / "state"
    monkeypatch.setattr("cdex.paths.WORKSPACE_ROOT", workspace_root)
    first = tmp_path / "one" / "project"
    second = tmp_path / "two" / "project"
    first.mkdir(parents=True)
    second.mkdir(parents=True)

    first_state = workspace_data_root(first)
    second_state = workspace_data_root(second)

    assert first_state.parent == workspace_root
    assert second_state.parent == workspace_root
    assert first_state.name.startswith("project-")
    assert first_state != second_state
