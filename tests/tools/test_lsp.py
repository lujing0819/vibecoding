from contextlib import contextmanager

from cdex.tools.lsp import _find_position, create_lsp_tools


def position(line, character):
    return {"line": line, "character": character}


def location(uri, line, character):
    start = position(line, character)
    return {"uri": uri, "range": {"start": start, "end": position(line, character + 3)}}


class FakeLsp:
    @contextmanager
    def start_server(self):
        yield self

    def request_definition(self, path, line, column):
        assert path == "sample.py"
        assert (line, column) in {(4, 4), (0, 4)}
        return [location("file:///workspace/sample.py", 0, 4)]

    def request_document_symbols(self, path):
        return ([{
            "name": "target",
            "kind": 12,
            "location": location("file:///workspace/sample.py", 0, 4),
        }], None)

    def request_references(self, path, line, column):
        return [
            location("file:///workspace/sample.py", 0, 4),
            location("file:///workspace/sample.py", 4, 4),
        ]

    def request_prepare_call_hierarchy(self, path, line, column):
        return [{
            "name": "target",
            "kind": 12,
            "uri": "file:///workspace/sample.py",
            "range": {"start": position(0, 0), "end": position(1, 0)},
        }]

    def request_incoming_calls(self, target):
        return [{
            "from": {
                "name": "caller",
                "kind": 12,
                "uri": "file:///workspace/sample.py",
                "range": {"start": position(3, 0), "end": position(5, 0)},
            },
            "fromRanges": [{"start": position(4, 4), "end": position(4, 10)}],
        }]

    def request_outgoing_calls(self, target):
        return [{
            "to": {
                "name": "callee",
                "kind": 12,
                "uri": "file:///workspace/sample.py",
                "range": {"start": position(7, 0), "end": position(8, 0)},
            },
            "fromRanges": [{"start": position(0, 4), "end": position(0, 10)}],
        }]


def tools_by_name(tmp_path):
    (tmp_path / "sample.py").write_text("def target(): pass\n", encoding="utf-8")
    tools = create_lsp_tools(
        tmp_path,
        server_factory=lambda language, root, timeout: FakeLsp(),
    )
    return {tool.name: tool for tool in tools}


def test_lsp_definition_returns_structured_location(tmp_path):
    response = tools_by_name(tmp_path)["lsp_definition"].invoke(
        {"file_path": "sample.py", "line": 4, "column": 4}
    )

    assert response["status"] == "ok"
    definition = response["detail"]["definitions"][0]
    assert definition["file_path"].endswith("workspace/sample.py")
    assert definition["range"]["start"] == {"line": 0, "character": 4}


def test_lsp_definition_accepts_file_and_symbol_name(tmp_path):
    response = tools_by_name(tmp_path)["lsp_definition"].invoke(
        {"file_path": "sample.py", "symbol_name": "target"}
    )

    definition = response["detail"]["definitions"][0]
    assert definition["range"]["start"] == {"line": 0, "character": 4}


def test_lsp_references_filters_declaration(tmp_path):
    tool = tools_by_name(tmp_path)["lsp_references"]

    without = tool.invoke({"file_path": "sample.py", "line": 4, "column": 4})
    with_declaration = tool.invoke({
        "file_path": "sample.py",
        "line": 4,
        "column": 4,
        "include_declaration": True,
    })

    assert without["detail"]["total_count"] == 1
    assert without["detail"]["references"][0]["is_declaration"] is False
    assert with_declaration["detail"]["total_count"] == 2


def test_lsp_references_accepts_file_and_symbol_name(tmp_path):
    response = tools_by_name(tmp_path)["lsp_references"].invoke(
        {"file_path": "sample.py", "symbol_name": "target"}
    )

    assert response["status"] == "ok"
    assert response["detail"]["total_count"] == 1


def test_lsp_call_hierarchy_returns_incoming_and_outgoing(tmp_path):
    response = tools_by_name(tmp_path)["lsp_call_hierarchy"].invoke(
        {"file_path": "sample.py", "line": 4, "column": 4}
    )

    detail = response["detail"]
    assert detail["target"]["name"] == "target"
    assert detail["incoming_calls"][0]["item"]["name"] == "caller"
    assert detail["outgoing_calls"][0]["item"]["name"] == "callee"


def test_lsp_returns_no_server_for_unsupported_file(tmp_path):
    (tmp_path / "notes.txt").write_text("notes", encoding="utf-8")
    tool = create_lsp_tools(tmp_path)[0]

    response = tool.invoke({"file_path": "notes.txt", "line": 0, "column": 0})

    assert response["status"] == "unavailable"
    assert response["reason"] == "no_server"


def test_lsp_denies_path_outside_workspace(tmp_path):
    tool = create_lsp_tools(tmp_path)[0]

    response = tool.invoke({"file_path": "../sample.py", "line": 0, "column": 0})

    assert response["status"] == "denied"


def test_find_position_uses_zero_based_coordinates(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text("first target\nsecond target\n", encoding="utf-8")

    assert _find_position(source, "target") == (0, 6)
    assert _find_position(source, "target", occurrence=2) == (1, 7)


def test_lsp_definition_resolves_imported_symbol_by_name(tmp_path):
    (tmp_path / "module.py").write_text("def quick_sort(values):\n    return values\n", encoding="utf-8")
    (tmp_path / "test.py").write_text(
        "from module import quick_sort\nprint(quick_sort([2, 1]))\n",
        encoding="utf-8",
    )
    tool = {item.name: item for item in create_lsp_tools(tmp_path)}["lsp_definition"]

    response = tool.invoke({"file_path": "test.py", "symbol_name": "quick_sort"})

    assert response["status"] == "ok"
    assert response["detail"]["definitions"][0]["file_path"] == "module.py"
    assert response["detail"]["definitions"][0]["range"]["start"]["line"] == 0
