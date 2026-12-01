from cdex.tools.memory_reader import create_memory_read_tool


def test_memory_read_reads_only_memory_text(tmp_path):
    memory_root = tmp_path / "memory"
    graph = memory_root / "graph"
    graph.mkdir(parents=True)
    (graph / "topic.md").write_text("长期记忆内容", encoding="utf-8")
    tool = create_memory_read_tool(memory_root)

    response = tool.invoke({"path": "memory/graph/topic.md"})

    assert response["status"] == "ok"
    assert response["detail"]["path"] == "memory/graph/topic.md"
    assert response["detail"]["content"] == "长期记忆内容"


def test_memory_read_denies_files_outside_memory_root(tmp_path):
    memory_root = tmp_path / "memory"
    memory_root.mkdir()
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    tool = create_memory_read_tool(memory_root)

    response = tool.invoke({"path": "secret.txt"})

    assert response["status"] == "denied"


def test_memory_read_denies_binary_files(tmp_path):
    memory_root = tmp_path / "memory"
    memory_root.mkdir()
    (memory_root / "data.db").write_bytes(b"binary")
    tool = create_memory_read_tool(memory_root)

    response = tool.invoke({"path": "memory/data.db"})

    assert response["status"] == "denied"
