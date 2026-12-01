from cdex.tools.semantic_search import SemanticSearchInput, SemanticSearchService


def fake_embedder(texts):
    return [[float("retry" in text.lower()), float("database" in text.lower())] for text in texts]


def test_semantic_search_returns_line_citation(tmp_path):
    (tmp_path / "database.py").write_text(
        "connect()\nretry database connection\nclose()\n",
        encoding="utf-8",
    )
    service = SemanticSearchService(tmp_path, fake_embedder, chunk_lines=2)

    response = service.search(SemanticSearchInput(query="database retry", top_k=1))

    assert response["status"] == "ok"
    assert response["detail"]["matches"][0]["citation"] == "database.py:L1-L2"


def test_semantic_search_without_embedder_degrades(tmp_path):
    service = SemanticSearchService(tmp_path)

    response = service.search(SemanticSearchInput(query="anything"))

    assert response["status"] == "unavailable"
    assert response["reason"] == "vector_unavailable"


def test_semantic_search_maps_embedder_failure(tmp_path):
    (tmp_path / "example.py").write_text("value = 1\n", encoding="utf-8")

    def unavailable_embedder(texts):
        raise ConnectionError("offline")

    service = SemanticSearchService(tmp_path, unavailable_embedder)

    response = service.search(SemanticSearchInput(query="value"))

    assert response["status"] == "unavailable"
    assert response["reason"] == "vector_unavailable"


def test_semantic_search_rejects_path_escape(tmp_path):
    service = SemanticSearchService(tmp_path, fake_embedder)

    response = service.search(SemanticSearchInput(query="secret", path=".."))

    assert response["status"] == "failed"
    assert response["reason"] == "semantic_index_failed"
