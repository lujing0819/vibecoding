"""通过 MinerU 在线 API 将文档和图片解析为 Markdown 文本。"""

from __future__ import annotations

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
import hashlib
import io
import os
import time
from pathlib import Path
from typing import Any, Sequence
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import requests

from cdex.model import mineru_model_version, record_model_usage
from cdex.paths import ENV_PATH


MINERU_API_ROOT = "https://mineru.net/api/v4"
SUPPORTED_SUFFIXES = frozenset(
    {
        ".pdf", ".png", ".jpg", ".jpeg", ".jp2", ".webp", ".gif", ".bmp",
        ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx",
    }
)
PENDING_STATES = frozenset(
    {"waiting-file", "uploading", "pending", "running", "converting"}
)
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".jp2", ".webp", ".gif", ".bmp"})
_MINERU_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cdex-mineru")
_MINERU_JOBS: dict[Path, Future[None]] = {}


def parse_document(path: str | Path) -> str:
    """使用本地工具快速解析文档，不等待 MinerU。"""
    source = Path(path).resolve()
    if not source.is_file():
        raise ValueError(f"文档不存在或不是文件: {source}")
    if source.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文档格式: {source.suffix.lower()}")

    suffix = source.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf_local(source)
    if suffix == ".docx":
        return _parse_openxml(source, "word/document.xml", {"t", "tab", "br", "cr"})
    if suffix == ".pptx":
        return _parse_pptx_local(source)
    if suffix == ".xlsx":
        return _parse_xlsx_local(source)
    if suffix in IMAGE_SUFFIXES:
        return _parse_image_local(source)
    return f"{source.name} 正在使用 MinerU 后台解析，完成后将自动更新此文件。"


def schedule_mineru_parse(
    path: str | Path,
    target: str | Path,
    *,
    source_md5: str,
) -> Future[None] | None:
    """后台运行 MinerU，并在源文件未变化时原子覆盖固定结果路径。"""
    source = Path(path).resolve()
    destination = Path(target).resolve()
    completed_marker = destination.with_suffix(destination.suffix + ".mineru.done")
    try:
        if completed_marker.read_text(encoding="ascii").strip() == source_md5:
            return None
    except OSError:
        pass
    running = _MINERU_JOBS.get(destination)
    if running is not None and not running.done():
        return running
    try:
        _mineru_token()
    except RuntimeError:
        return None
    future = _MINERU_EXECUTOR.submit(
        _parse_and_replace, source, destination, source_md5
    )
    _MINERU_JOBS[destination] = future
    future.add_done_callback(lambda completed: _MINERU_JOBS.pop(destination, None))
    return future


def _parse_and_replace(source: Path, target: Path, source_md5: str) -> None:
    try:
        markdown = _parse_with_mineru(source)
        if _file_md5(source) != source_md5:
            return
        temporary = target.with_suffix(target.suffix + ".mineru.tmp")
        temporary.write_text(markdown, encoding="utf-8")
        temporary.replace(target)
        target.with_suffix(target.suffix + ".mineru.done").write_text(
            source_md5, encoding="ascii"
        )
        target.with_suffix(target.suffix + ".mineru.error").unlink(missing_ok=True)
    except Exception as error:
        error_path = target.with_suffix(target.suffix + ".mineru.error")
        error_path.write_text(str(error), encoding="utf-8")


def _parse_with_mineru(source: Path) -> str:
    """同步完成 MinerU 上传、轮询和结果下载。"""

    token = _mineru_token()
    poll_interval = _positive_float_env("MINERU_POLL_INTERVAL_SECONDS", 2.0)
    timeout = _positive_float_env("MINERU_TIMEOUT_SECONDS", 600.0)
    model_version = mineru_model_version()
    headers = {"Authorization": f"Bearer {token}"}
    data_id = hashlib.sha256(str(source).encode("utf-8")).hexdigest()[:24]

    submission = _json_request(
        "POST",
        f"{MINERU_API_ROOT}/file-urls/batch",
        headers=headers,
        json={
            "files": [{"name": source.name, "data_id": data_id}],
            "model_version": model_version,
        },
    )
    batch_id = _required_string(submission, "batch_id")
    file_urls = submission.get("file_urls")
    if not isinstance(file_urls, list) or not file_urls or not isinstance(file_urls[0], str):
        raise RuntimeError("MinerU 未返回文件上传 URL")

    with source.open("rb") as stream:
        upload = requests.put(file_urls[0], data=stream, timeout=timeout)
    _raise_http_error(upload, "MinerU 文件上传失败")

    result = _wait_for_result(
        batch_id,
        data_id,
        headers=headers,
        poll_interval=poll_interval,
        timeout=timeout,
    )
    record_model_usage(model_version, "parse", "mineru", result.get("usage"))
    zip_url = result.get("full_zip_url")
    if not isinstance(zip_url, str) or not zip_url:
        raise RuntimeError("MinerU 任务完成但未返回结果下载 URL")
    response = requests.get(zip_url, timeout=timeout)
    _raise_http_error(response, "MinerU 结果下载失败")
    return _markdown_from_zip(response.content)


def _parse_pdf_local(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise RuntimeError("本地解析 PDF 需要安装 pypdf") from error
    reader = PdfReader(path)
    return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()


def _parse_openxml(path: Path, member: str, names: set[str]) -> str:
    with ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read(member))
    parts: list[str] = []
    for node in root.iter():
        name = node.tag.rsplit("}", 1)[-1]
        if name == "t" and node.text:
            parts.append(node.text)
        elif name == "tab":
            parts.append("\t")
        elif name in {"br", "cr", "p"}:
            parts.append("\n")
    return "\n".join(line.strip() for line in "".join(parts).splitlines() if line.strip())


def _parse_pptx_local(path: Path) -> str:
    with ZipFile(path) as archive:
        slides = sorted(
            name for name in archive.namelist()
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        texts = []
        for slide in slides:
            root = ElementTree.fromstring(archive.read(slide))
            texts.append(" ".join(
                node.text for node in root.iter()
                if node.tag.rsplit("}", 1)[-1] == "t" and node.text
            ))
    return "\n\n".join(text for text in texts if text).strip()


def _parse_xlsx_local(path: Path) -> str:
    with ZipFile(path) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [
                "".join(node.text or "" for node in item.iter() if node.tag.rsplit("}", 1)[-1] == "t")
                for item in root.iter() if item.tag.rsplit("}", 1)[-1] == "si"
            ]
        rows: list[str] = []
        for name in sorted(n for n in archive.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
            root = ElementTree.fromstring(archive.read(name))
            for row in (node for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "row"):
                values = []
                for cell in (node for node in row if node.tag.rsplit("}", 1)[-1] == "c"):
                    value = next((node.text or "" for node in cell.iter() if node.tag.rsplit("}", 1)[-1] == "v"), "")
                    if cell.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                        value = shared[int(value)]
                    values.append(value)
                rows.append("\t".join(values))
    return "\n".join(row for row in rows if row.strip())


def _parse_image_local(path: Path) -> str:
    try:
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(path), lang="chi_sim+eng").strip()
    except (ImportError, OSError, RuntimeError):
        return f"{path.name} 正在使用 MinerU 后台进行 OCR，完成后将自动更新此文件。"


def _file_md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _wait_for_result(
    batch_id: str,
    data_id: str,
    *,
    headers: dict[str, str],
    poll_interval: float,
    timeout: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    url = f"{MINERU_API_ROOT}/extract-results/batch/{batch_id}"
    while True:
        payload = _json_request("GET", url, headers=headers)
        result = _select_extract_result(payload, data_id)
        state = str(result.get("state", "")).lower()
        if state == "done":
            return result
        if state == "failed":
            reason = result.get("err_msg") or "未知错误"
            raise RuntimeError(f"MinerU 解析失败: {reason}")
        if state and state not in PENDING_STATES:
            raise RuntimeError(f"MinerU 返回未知任务状态: {state}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"等待 MinerU 解析超时（batch_id={batch_id}）")
        time.sleep(min(poll_interval, remaining))


def _json_request(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    response = requests.request(method, url, timeout=30, **kwargs)
    _raise_http_error(response, f"MinerU API 请求失败: {method} {url}")
    try:
        payload = response.json()
    except ValueError as error:
        raise RuntimeError("MinerU API 返回了无效 JSON") from error
    if not isinstance(payload, dict):
        raise RuntimeError("MinerU API 返回格式无效")
    if payload.get("code") != 0:
        raise RuntimeError(f"MinerU API 错误: {payload.get('msg', '未知错误')}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("MinerU API 响应缺少 data")
    return data


def _select_extract_result(data: dict[str, Any], data_id: str) -> dict[str, Any]:
    candidates = data.get("extract_results", data.get("extract_result"))
    if isinstance(candidates, dict):
        return candidates
    if isinstance(candidates, list):
        valid = [item for item in candidates if isinstance(item, dict)]
        for item in valid:
            if item.get("data_id") == data_id:
                return item
        if len(valid) == 1:
            return valid[0]
    if "state" in data:
        return data
    raise RuntimeError("MinerU 查询响应缺少解析任务结果")


def _markdown_from_zip(content: bytes) -> str:
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            markdown_files = [
                name for name in archive.namelist() if name.lower().endswith("full.md")
            ]
            if not markdown_files:
                raise RuntimeError("MinerU 结果包中缺少 full.md")
            return archive.read(markdown_files[0]).decode("utf-8-sig").strip()
    except BadZipFile as error:
        raise RuntimeError("MinerU 返回的结果不是有效 ZIP 文件") from error


def _mineru_token() -> str:
    token = os.environ.get("MINERU_API_TOKEN") or os.environ.get("MINERU_TOKEN")
    if not token and ENV_PATH.is_file():
        for raw_line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() in {"MINERU_API_TOKEN", "MINERU_TOKEN"}:
                token = value.strip().strip('"\'')
                break
    if not token:
        raise RuntimeError(
            f"缺少 MinerU Token，请设置 MINERU_API_TOKEN 或写入 {ENV_PATH}"
        )
    return token


def _positive_float_env(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, str(default)))
    except ValueError as error:
        raise RuntimeError(f"{name} 必须是数字") from error
    if value <= 0:
        raise RuntimeError(f"{name} 必须大于零")
    return value


def _required_string(data: dict[str, Any], name: str) -> str:
    value = data.get(name)
    if not isinstance(value, str) or not value:
        raise RuntimeError(f"MinerU API 响应缺少 {name}")
    return value


def _raise_http_error(response: requests.Response, message: str) -> None:
    try:
        response.raise_for_status()
    except requests.RequestException as error:
        raise RuntimeError(f"{message}: HTTP {response.status_code}") from error


def main(argv: Sequence[str] | None = None) -> int:
    """从命令行同步运行 MinerU，并将 Markdown 结果写入标准输出。"""
    parser = argparse.ArgumentParser(description="使用 MinerU 将文档或图片解析为 Markdown")
    parser.add_argument("path", type=Path, help="要解析的文档或图片路径")
    args = parser.parse_args(argv)
    print(_parse_with_mineru(args.path.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
