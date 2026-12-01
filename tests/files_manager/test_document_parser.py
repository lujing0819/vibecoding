import io
from zipfile import ZipFile

import pytest
import requests

import cdex.files_manager.document_parser as document_parser
from cdex.files_manager.document_parser import parse_document


class FakeResponse:
    def __init__(self, *, payload=None, content=b"", status_code=200):
        self.payload = payload
        self.content = content
        self.status_code = status_code

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _result_zip(markdown: str) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("result/full.md", markdown)
    return output.getvalue()


@pytest.mark.parametrize(
    "suffix",
    [
        ".pdf", ".png", ".jpg", ".jpeg", ".jp2", ".webp", ".gif", ".bmp",
        ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx",
    ],
)
def test_mineru_parse_submits_uploads_polls_and_downloads(
    suffix, monkeypatch, tmp_path
):
    source = tmp_path / f"sample{suffix}"
    source.write_bytes(b"document-content")
    requests_seen = []
    states = iter(["pending", "done"])

    def fake_request(method, url, **kwargs):
        requests_seen.append((method, url, kwargs))
        if method == "POST":
            return FakeResponse(
                payload={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": ["https://upload.test/file"],
                    },
                }
            )
        state = next(states)
        result = {"data_id": kwargs.get("unused"), "state": state}
        if state == "done":
            result["full_zip_url"] = "https://download.test/result.zip"
        return FakeResponse(
            payload={"code": 0, "data": {"extract_results": [result]}}
        )

    uploaded = {}

    def fake_put(url, data, timeout):
        uploaded["url"] = url
        uploaded["content"] = data.read()
        return FakeResponse()

    monkeypatch.setenv("MINERU_API_TOKEN", "secret")
    monkeypatch.setenv("MINERU_POLL_INTERVAL_SECONDS", "0.001")
    monkeypatch.setattr(document_parser.requests, "request", fake_request)
    monkeypatch.setattr(document_parser.requests, "put", fake_put)
    monkeypatch.setattr(
        document_parser.requests,
        "get",
        lambda url, timeout: FakeResponse(content=_result_zip("# 解析结果\n正文")),
    )

    assert document_parser._parse_with_mineru(source) == "# 解析结果\n正文"
    assert requests_seen[0][0] == "POST"
    assert requests_seen[0][2]["json"]["files"][0]["name"] == source.name
    assert requests_seen[0][2]["json"]["model_version"] == "vlm"
    assert requests_seen[0][2]["headers"]["Authorization"] == "Bearer secret"
    assert uploaded == {
        "url": "https://upload.test/file",
        "content": b"document-content",
    }
    assert [item[0] for item in requests_seen] == ["POST", "GET", "GET"]


def test_mineru_parse_reports_failed_task(monkeypatch, tmp_path):
    source = tmp_path / "broken.pdf"
    source.write_bytes(b"pdf")
    responses = iter(
        [
            FakeResponse(
                payload={
                    "code": 0,
                    "data": {"batch_id": "batch-1", "file_urls": ["https://upload"]},
                }
            ),
            FakeResponse(
                payload={
                    "code": 0,
                    "data": {
                        "extract_result": {"state": "failed", "err_msg": "格式错误"}
                    },
                }
            ),
        ]
    )
    monkeypatch.setenv("MINERU_API_TOKEN", "secret")
    monkeypatch.setattr(
        document_parser.requests, "request", lambda *args, **kwargs: next(responses)
    )
    monkeypatch.setattr(document_parser.requests, "put", lambda *args, **kwargs: FakeResponse())

    with pytest.raises(RuntimeError, match="格式错误"):
        document_parser._parse_with_mineru(source)


def test_mineru_parse_requires_token(monkeypatch, tmp_path):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"pdf")
    monkeypatch.delenv("MINERU_API_TOKEN", raising=False)
    monkeypatch.delenv("MINERU_TOKEN", raising=False)
    monkeypatch.setattr(document_parser, "ENV_PATH", tmp_path / "missing.env")

    with pytest.raises(RuntimeError, match="MINERU_API_TOKEN"):
        document_parser._parse_with_mineru(source)


def test_parse_document_rejects_unsupported_format(tmp_path):
    source = tmp_path / "sample.txt"
    source.write_text("text", encoding="utf-8")

    with pytest.raises(ValueError, match="不支持的文档格式"):
        parse_document(source)


def test_parse_document_returns_local_pdf_text_without_mineru(monkeypatch, tmp_path):
    class FakePage:
        def extract_text(self):
            return "本地内容"

    class FakeReader:
        def __init__(self, path):
            self.pages = [FakePage()]

    monkeypatch.setattr("pypdf.PdfReader", FakeReader)
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"pdf")

    assert parse_document(source) == "本地内容"


def test_background_mineru_atomically_overwrites_same_target(monkeypatch, tmp_path):
    source = tmp_path / "resume.pdf"
    source.write_bytes(b"version-one")
    target = tmp_path / "resume-stable.txt"
    target.write_text("本地结果", encoding="utf-8")
    digest = document_parser._file_md5(source)
    monkeypatch.setattr(document_parser, "_parse_with_mineru", lambda path: "MinerU 结果")

    document_parser._parse_and_replace(source, target, digest)

    assert target.name == "resume-stable.txt"
    assert target.read_text(encoding="utf-8") == "MinerU 结果"
    assert target.with_suffix(".txt.mineru.done").read_text(encoding="ascii") == digest


def test_old_mineru_task_does_not_overwrite_changed_source(monkeypatch, tmp_path):
    source = tmp_path / "resume.pdf"
    source.write_bytes(b"version-one")
    old_digest = document_parser._file_md5(source)
    target = tmp_path / "resume-stable.txt"
    target.write_text("新版本本地结果", encoding="utf-8")
    source.write_bytes(b"version-two")
    monkeypatch.setattr(document_parser, "_parse_with_mineru", lambda path: "旧 MinerU 结果")

    document_parser._parse_and_replace(source, target, old_digest)

    assert target.read_text(encoding="utf-8") == "新版本本地结果"
