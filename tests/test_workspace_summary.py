import json
from zipfile import ZipFile

import cdex.workspace_summary as workspace_summary
from cdex.workspace_summary import build_workspace_summary, main


def _use_workspace_state(tmp_path, monkeypatch):
    state_root = tmp_path.parent / f"{tmp_path.name}-user-state"
    monkeypatch.setattr(
        workspace_summary, "workspace_data_root", lambda root: state_root
    )
    monkeypatch.setattr(workspace_summary, "schedule_mineru_parse", lambda *args, **kwargs: None)
    return state_root


def test_workspace_summary_contains_preview_count_and_relative_path(tmp_path, monkeypatch):
    _use_workspace_state(tmp_path, monkeypatch)
    source = tmp_path / "src" / "greeting.txt"
    source.parent.mkdir()
    source.write_bytes("你好\nworld".encode("utf-8"))

    summary = build_workspace_summary(tmp_path)

    assert "src/greeting.txt | 前100字: 你好 world | 总字数: 8" in summary
    assert "使用 read_file 打开对应的项目相对路径" in summary
    assert "PDF/DOCX 应打开该条目中的解析文件路径" in summary


def test_workspace_summary_limits_preview_to_one_hundred_characters(tmp_path, monkeypatch):
    _use_workspace_state(tmp_path, monkeypatch)
    source = tmp_path / "long.txt"
    source.write_text("a" * 120, encoding="utf-8")

    summary = build_workspace_summary(tmp_path)

    assert f"前100字: {'a' * 100} | 总字数: 120" in summary
    assert "a" * 101 not in summary


def test_workspace_summary_skips_secrets_dependencies_and_binary_files(tmp_path, monkeypatch):
    _use_workspace_state(tmp_path, monkeypatch)
    (tmp_path / ".env").write_text("SECRET=value", encoding="utf-8")
    (tmp_path / "private.pem").write_text("secret key", encoding="utf-8")
    dependency = tmp_path / "node_modules" / "package.js"
    dependency.parent.mkdir()
    dependency.write_text("dependency", encoding="utf-8")
    (tmp_path / "binary.bin").write_bytes(b"text\x00binary")
    (tmp_path / "visible.py").write_text("print('ok')", encoding="utf-8")

    summary = build_workspace_summary(tmp_path)

    assert "visible.py" in summary
    assert ".env" not in summary
    assert "private.pem" not in summary
    assert "node_modules" not in summary
    assert "binary.bin" not in summary


def test_workspace_summary_main_prints_requested_workspace(tmp_path, capsys, monkeypatch):
    _use_workspace_state(tmp_path, monkeypatch)
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")

    assert main([str(tmp_path)]) == 0

    output = capsys.readouterr().out
    assert "app.py | 前100字: print('hello') | 总字数: 14" in output


def test_workspace_summary_reuses_cached_metadata_when_md5_matches(tmp_path, monkeypatch):
    _use_workspace_state(tmp_path, monkeypatch)
    source = tmp_path / "cached.txt"
    source.write_text("unchanged", encoding="utf-8")
    first_summary = build_workspace_summary(tmp_path)

    def fail_if_reparsed(path):
        raise AssertionError(f"不应重新解析未变化文件: {path}")

    monkeypatch.setattr(workspace_summary, "_read_text_metadata", fail_if_reparsed)

    assert build_workspace_summary(tmp_path) == first_summary


def test_workspace_summary_refreshes_cache_after_content_changes(tmp_path, monkeypatch):
    state_root = _use_workspace_state(tmp_path, monkeypatch)
    source = tmp_path / "changed.txt"
    source.write_text("before", encoding="utf-8")
    build_workspace_summary(tmp_path)
    source.write_text("after change", encoding="utf-8")

    summary = build_workspace_summary(tmp_path)
    cache = json.loads(
        (state_root / "workspace_summary_cache.json").read_text(encoding="utf-8")
    )

    assert "changed.txt | 前100字: after change | 总字数: 12" in summary
    assert cache["files"]["changed.txt"]["preview"] == "after change"


def test_workspace_summary_parses_docx_and_reuses_md5_cache(tmp_path, monkeypatch):
    state_root = _use_workspace_state(tmp_path, monkeypatch)
    parsed_root = state_root / "files"
    monkeypatch.setattr(
        workspace_summary, "parse_document", lambda path: "这是解析后的产品说明"
    )
    document = tmp_path / "产品说明.docx"
    xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
    <w:body><w:p><w:r><w:t>这是解析后的产品说明</w:t></w:r></w:p></w:body></w:document>"""
    with ZipFile(document, "w") as archive:
        archive.writestr("word/document.xml", xml)

    first_summary = build_workspace_summary(tmp_path)
    cache = json.loads(
        (state_root / "workspace_summary_cache.json").read_text(encoding="utf-8")
    )
    parsed_path = cache["files"]["产品说明.docx"]["parsed_path"]

    assert "这是解析后的产品说明" in first_summary
    assert f"解析文件: {parsed_path}" in first_summary
    assert parsed_root == workspace_summary.Path(parsed_path).parent
    assert workspace_summary.Path(parsed_path).read_text(encoding="utf-8") == "这是解析后的产品说明"

    monkeypatch.setattr(
        workspace_summary,
        "parse_document",
        lambda path: (_ for _ in ()).throw(AssertionError("MD5 命中时不应重新解析")),
    )
    assert build_workspace_summary(tmp_path) == first_summary


def test_workspace_summary_reports_document_parse_failure(tmp_path, monkeypatch):
    _use_workspace_state(tmp_path, monkeypatch)
    document = tmp_path / "broken.pdf"
    document.write_bytes(b"not a pdf")
    monkeypatch.setattr(
        workspace_summary,
        "parse_document",
        lambda path: (_ for _ in ()).throw(RuntimeError("缺少 PDF 解析器")),
    )

    summary = build_workspace_summary(tmp_path)

    assert "broken.pdf | 文档解析失败: 缺少 PDF 解析器" in summary
