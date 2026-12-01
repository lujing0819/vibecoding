from cdex.tools.local_execute import create_local_execute_tool


def test_local_execute_runs_pure_python_file(tmp_path):
    script = tmp_path / "pure.py"
    script.write_text("print(sum(range(6)))", encoding="utf-8")
    tool = create_local_execute_tool(tmp_path)

    response = tool.invoke({"command": "python pure.py"})

    assert response["status"] == "ok"
    assert response["detail"] == {"exit_code": 0, "output": "15"}


def test_local_execute_runs_pure_inline_python(tmp_path):
    tool = create_local_execute_tool(tmp_path)

    response = tool.invoke({"command": "python -c \"print(sorted([3, 1, 2]))\""})

    assert response["status"] == "ok"
    assert response["detail"]["output"] == "[1, 2, 3]"


def test_local_execute_routes_file_write_to_sandbox(tmp_path):
    script = tmp_path / "write.py"
    script.write_text("open('output.txt', 'w').write('data')", encoding="utf-8")
    tool = create_local_execute_tool(tmp_path)

    response = tool.invoke({"command": "python write.py"})

    assert response["status"] == "denied"
    assert response["reason"] == "sandbox_required"
    assert response["detail"]["next_tool"] == "code_tool"
    assert response["detail"]["command"] == "python write.py"
    assert response["detail"]["required_files"] == ["write.py"]
    assert "code_tool(command=command)" in response["detail"]["instruction"]
    assert not (tmp_path / "output.txt").exists()


def test_local_execute_routes_delete_and_environment_changes_to_sandbox(tmp_path):
    delete_script = tmp_path / "delete.py"
    delete_script.write_text("import os\nos.remove('target.txt')", encoding="utf-8")
    env_script = tmp_path / "env.py"
    env_script.write_text("import os\nos.environ['MODE'] = 'changed'", encoding="utf-8")
    tool = create_local_execute_tool(tmp_path)

    deleted = tool.invoke({"command": "python delete.py"})
    environment = tool.invoke({"command": "python env.py"})

    assert deleted["reason"] == "sandbox_required"
    assert environment["reason"] == "sandbox_required"


def test_local_execute_rejects_unknown_calls_and_shell_commands(tmp_path):
    script = tmp_path / "unknown.py"
    script.write_text("mystery()", encoding="utf-8")
    tool = create_local_execute_tool(tmp_path)

    unknown = tool.invoke({"command": "python unknown.py"})
    shell = tool.invoke({"command": "python unknown.py && echo unsafe"})

    assert unknown["reason"] == "sandbox_required"
    assert shell["reason"] == "sandbox_required"


def test_local_execute_routes_unknown_import_to_sandbox(tmp_path):
    script = tmp_path / "imported.py"
    script.write_text("import third_party_module\nprint('done')", encoding="utf-8")
    tool = create_local_execute_tool(tmp_path)

    response = tool.invoke({"command": "python imported.py"})

    assert response["reason"] == "sandbox_required"
