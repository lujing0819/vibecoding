import json

import cdex.tools.file_reader as file_reader

from langchain_core.messages import AIMessage
from langchain_core.documents import Document

from cdex.config import FileReadConfig
from cdex.tools.file_reader import BailianReranker, create_query_read_file_tool, main


class FakeModel:
    def __init__(self, summary="相关摘要"):
        self.summary = summary
        self.messages = None

    def invoke(self, messages):
        self.messages = messages
        return AIMessage(content=self.summary)


def test_query_read_file_reads_small_file_directly(tmp_path):
    (tmp_path / "notes.txt").write_text("目标内容", encoding="utf-8")
    tool = create_query_read_file_tool(
        tmp_path,
        FileReadConfig(direct_max_tokens=3000, medium_max_tokens=10000),
        FakeModel(),
    )

    response = tool.invoke(
        {"query": "目标是什么", "file_path": "notes.txt", "file_tokens": 2999}
    )

    assert response["status"] == "ok"
    assert response["detail"]["strategy"] == "direct"
    assert response["detail"]["content"] == "目标内容"
    assert response["detail"]["token_estimated"] is False


def test_query_read_file_estimates_missing_tokens_from_file_size(tmp_path):
    (tmp_path / "notes.txt").write_text("a" * 40, encoding="utf-8")
    tool = create_query_read_file_tool(tmp_path, FileReadConfig(), FakeModel())

    response = tool.invoke({"query": "内容", "file_path": "notes.txt"})

    assert response["status"] == "ok"
    assert response["detail"]["file_tokens"] == 10
    assert response["detail"]["token_estimated"] is True


def test_query_read_file_summarizes_medium_file_for_query(tmp_path):
    (tmp_path / "notes.txt").write_text("项目预算是 100 万元。其他无关内容。", encoding="utf-8")
    model = FakeModel("项目预算为 100 万元。")
    tool = create_query_read_file_tool(tmp_path, FileReadConfig(), model)

    medium = tool.invoke(
        {"query": "项目预算是多少", "file_path": "notes.txt", "file_tokens": 3000}
    )

    assert medium["status"] == "ok"
    assert medium["detail"]["strategy"] == "query_summary"
    assert medium["detail"]["summary"] == "项目预算为 100 万元。"
    prompt = model.messages[1].content
    assert "项目预算是多少" in prompt
    assert "项目预算是 100 万元。其他无关内容。" in prompt
    assert "只提取与用户 query 直接相关" in model.messages[0].content


def test_query_read_file_builds_and_reuses_large_file_rag_index(tmp_path, monkeypatch):
    state_root = tmp_path / "user-state"
    monkeypatch.setattr(file_reader, "workspace_data_root", lambda root: state_root)
    (tmp_path / "notes.txt").write_text(
        "普通内容。" * 500 + "项目预算为 100 万元。" + "其他内容。" * 500,
        encoding="utf-8",
    )
    model = FakeModel("项目预算为 100 万元。")
    tool = create_query_read_file_tool(tmp_path, FileReadConfig(), model)

    first = tool.invoke(
        {"query": "项目预算", "file_path": "notes.txt", "file_tokens": 10000}
    )
    second = tool.invoke(
        {"query": "项目预算", "file_path": "notes.txt", "file_tokens": 10000}
    )

    assert first["status"] == "ok"
    assert first["detail"]["strategy"] == "rag"
    assert first["detail"]["summary"] == "项目预算为 100 万元。"
    assert first["detail"]["index_cache_hit"] is False
    assert second["detail"]["index_cache_hit"] is True
    index_dir = file_reader.Path(first["detail"]["index_path"])
    assert index_dir.parent == state_root / "indexes"
    metadata = __import__("json").loads(
        (index_dir / "metadata.json").read_text(encoding="utf-8")
    )
    assert metadata["source"] == "notes.txt"
    assert len(metadata["md5"]) == 32
    assert (index_dir / "vector_store.json").is_file()


def test_query_read_file_rebuilds_rag_index_when_md5_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(
        file_reader, "workspace_data_root", lambda root: tmp_path / "user-state"
    )
    source = tmp_path / "large.txt"
    source.write_text("第一版内容" * 500, encoding="utf-8")
    tool = create_query_read_file_tool(tmp_path, FileReadConfig(), FakeModel())
    request = {"query": "内容", "file_path": "large.txt", "file_tokens": 10000}

    first = tool.invoke(request)
    source.write_text("第二版内容" * 500, encoding="utf-8")
    second = tool.invoke(request)

    assert first["detail"]["index_cache_hit"] is False
    assert second["detail"]["index_cache_hit"] is False


def test_query_read_file_denies_paths_outside_workspace(tmp_path):
    tool = create_query_read_file_tool(tmp_path, FileReadConfig(), FakeModel())

    response = tool.invoke(
        {"query": "secret", "file_path": "../secret.txt", "file_tokens": 1}
    )

    assert response["status"] == "denied"


def test_bailian_reranker_maps_ranked_indices(monkeypatch):
    documents = [Document(page_content="first"), Document(page_content="second")]

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(
                {"output": {"results": [{"index": 1}, {"index": 0}]}}
            ).encode("utf-8")

    captured = {}

    def fake_urlopen(request, timeout):
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["authorization"] = request.headers["Authorization"]
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    reranker = BailianReranker("secret", "qwen3-rerank", "https://example.test/rerank")

    ranked = reranker.rerank("target", documents, top_n=2)

    assert [document.page_content for document in ranked] == ["second", "first"]
    assert captured["payload"]["model"] == "qwen3-rerank"
    assert captured["payload"]["input"]["query"] == "target"
    assert captured["authorization"] == "Bearer secret"


def test_file_reader_main_uses_fixed_pdf_request(tmp_path, monkeypatch, capsys):
    captured = {}

    class CapturingReader:
        def read(self, request):
            captured["request"] = request
            return {
                "status": "ok",
                "reason": "",
                "retryable": False,
                "detail": {"summary": "fixed result"},
            }

    monkeypatch.setattr("cdex.tools.file_reader.load_config", lambda path: object())
    monkeypatch.setattr(
        "cdex.tools.file_reader._build_cli_reader", lambda config: CapturingReader()
    )
    monkeypatch.chdir(tmp_path)

    exit_code = main()

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["detail"]["summary"] == "fixed result"
    assert captured["request"].query == "这篇论文的核心结论是什么"
    assert captured["request"].file_path == "2609.23986v1.pdf"
    assert captured["request"].file_tokens is None
