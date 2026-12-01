from types import SimpleNamespace

from cdex.tools.code_tool import create_code_tool


class ExecuteOnlyBackend:
    def __init__(self, exit_code=0, output="ok"):
        self.exit_code = exit_code
        self.output = output
        self.executions = []

    def write(self, *args, **kwargs):
        raise AssertionError("纯 code_tool 不得写文件")

    def execute(self, command, timeout=None):
        self.executions.append((command, timeout))
        return SimpleNamespace(exit_code=self.exit_code, output=self.output)


def test_code_tool_only_executes_docker_command():
    backend = ExecuteOnlyBackend()
    tool = create_code_tool(backend)

    response = tool.invoke({"command": "python quicksort.py", "timeout": 30})

    assert response["status"] == "ok"
    assert backend.executions == [("python quicksort.py", 30)]
    assert response["detail"] == {
        "command": "python quicksort.py",
        "exit_code": 0,
        "output": "ok",
    }


def test_code_tool_returns_failed_exit_code():
    backend = ExecuteOnlyBackend(exit_code=1, output="failed")
    response = create_code_tool(backend).invoke({"command": "python app.py"})

    assert response["status"] == "failed"
    assert response["reason"] == "sandbox_command_failed"


def test_code_tool_description_states_pure_execution_boundary():
    description = create_code_tool(ExecuteOnlyBackend()).description

    assert "纯执行器" in description
    assert "没有 LLM、Agent、自主循环和文件写入能力" in description
    assert "write_file" in description
    assert "local_execute" in description
