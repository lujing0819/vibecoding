from cdex.tools.code_tool import create_code_tool
from cdex.tools.local_execute import create_local_execute_tool


class ExecuteOnlyBackend:
    pass


def test_langchain_tool_descriptions_define_safe_fallback(tmp_path):
    local_tool = create_local_execute_tool(tmp_path)
    code_tool = create_code_tool(ExecuteOnlyBackend())

    assert "AST 安全检查" in local_tool.description
    assert "detail.required_files" in local_tool.description
    assert "code_tool(command=detail.command)" in local_tool.description
    assert "命令文本本身没有直接看出" in local_tool.description
    assert "纯执行器" in code_tool.description
    assert "没有 LLM、Agent、自主循环和文件写入能力" in code_tool.description
    assert "命令表面没有明确副作用时" in code_tool.description
