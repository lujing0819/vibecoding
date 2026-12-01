from cdex.tools.lsp import create_lsp_tools


def test_lsp_tool_descriptions_require_symbol_navigation_first(tmp_path):
    tools = {tool.name: tool for tool in create_lsp_tools(tmp_path)}

    definition = tools["lsp_definition"].description
    references = tools["lsp_references"].description
    hierarchy = tools["lsp_call_hierarchy"].description

    assert "必须先调用" in definition
    assert "test.py" in definition and "quick_sort" in definition
    assert "不得先用 grep" in definition
    assert "必须先调用" in references
    assert "修改会影响哪里" in references
    assert "必须先调用" in hierarchy
    assert "调用链或调用层次" in hierarchy
