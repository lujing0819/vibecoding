"""实现 cdex 的 memory/build_memory_wiki_graph.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

from cdex.memory.environment import load_memory_env
from cdex.paths import MEMORY_ROOT, USER_DATA_ROOT

try:
    from openai import OpenAI
except ImportError as exc:
    raise SystemExit("请先安装依赖：pip install openai") from exc


ROOT = USER_DATA_ROOT
PROMPT_PATH = MEMORY_ROOT / "prompts" / "build_memory_wiki_graph.md"
SOURCE_DIR = MEMORY_ROOT / "notes"
DEFAULT_OUTPUT_DIR = MEMORY_ROOT / "graph"
MEMORY_PROMPT_PATH = MEMORY_ROOT / "memory_prompt.md"
STATE_FILENAME = ".processed_notes.json"
DEFAULT_BATCH_SIZE = 20


def load_env() -> None:
    """加载并返回所需数据。"""
    load_memory_env()


def read_sources(source_dir: Path) -> list[dict]:
    """读取、校验并返回目标内容。"""
    if not source_dir.exists():
        return []
    result = []
    paths = sorted(source_dir.glob("*.md"), key=lambda item: (item.stat().st_mtime, item.name))
    for path in paths:
        result.append({
            "path": path.relative_to(ROOT).as_posix(),
            "content": path.read_text(encoding="utf-8-sig"),
        })
    return result


def read_existing_graph(output_dir: Path) -> list[dict]:
    """读取、校验并返回目标内容。"""
    if not output_dir.exists():
        return []
    result = []
    for path in sorted(output_dir.glob("*.md")):
        result.append({
            "path": path.relative_to(ROOT).as_posix(),
            "content": path.read_text(encoding="utf-8-sig"),
        })
    if MEMORY_PROMPT_PATH.exists():
        result.append({
            "path": MEMORY_PROMPT_PATH.relative_to(ROOT).as_posix(),
            "content": MEMORY_PROMPT_PATH.read_text(encoding="utf-8-sig"),
        })
    return result


def read_processed(output_dir: Path) -> dict:
    """读取、校验并返回目标内容。"""
    path = output_dir / STATE_FILENAME
    if not path.exists():
        return {"files": {}}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"files": {}}
    return value if isinstance(value, dict) else {"files": {}}


def write_processed(output_dir: Path, sources: list[dict], processed: dict) -> None:
    """写入目标内容并维护相关状态。"""
    files = processed.setdefault("files", {})
    for source in sources:
        files[source["path"]] = {
            "sha256": hashlib.sha256(source["content"].encode("utf-8")).hexdigest()
        }
    (output_dir / STATE_FILENAME).write_text(
        json.dumps(processed, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def parse_json(content: str) -> dict:
    """解析输入并返回结构化结果。"""
    content = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL | re.IGNORECASE)
    if fenced:
        content = fenced.group(1).strip()
    result = json.loads(content)
    if not isinstance(result, dict):
        raise ValueError("模型输出必须是 JSON 对象")
    return result


def safe_relative_path(output_dir: Path, relative_path: str) -> Path:
    """实现 safe_relative_path 对应的内部处理逻辑。"""
    path = Path(relative_path.replace("/", os.sep))
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"拒绝写入目录外路径：{relative_path}")
    if path.parts[:2] == ("memory", "graph"):
        path = Path(*path.parts[2:])
    if not path.name.endswith(".md"):
        raise ValueError(f"Wiki 路径必须是 Markdown 文件：{relative_path}")
    return output_dir / path.name


def write_result(result: dict, output_dir: Path) -> None:
    """写入目标内容并维护相关状态。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    for item in result.get("wiki_documents", []):
        if item.get("operation") == "unchanged":
            continue
        path = safe_relative_path(output_dir, item["path"])
        markdown = item.get("markdown", "").strip()
        if not markdown:
            continue
        path.write_text(markdown + "\n", encoding="utf-8")
    for key, fallback_name in (("index", "memory_prompt.md"), ("summary", "agent_memory_summary.md")):
        item = result.get(key)
        if not item or item.get("operation") == "unchanged":
            continue
        if key == "index":
            path = MEMORY_PROMPT_PATH
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            path = safe_relative_path(output_dir, item.get("path", fallback_name))
        markdown = item.get("markdown", "").strip()
        if markdown:
            path.write_text(markdown + "\n", encoding="utf-8")


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    parser = argparse.ArgumentParser(description="将碎片记忆抽象为 Wiki 图谱")
    parser.add_argument("--source", type=Path, default=SOURCE_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "-n", "--batch-size", type=int, default=DEFAULT_BATCH_SIZE,
        help="每次提交给模型处理的未处理 notes 数量，默认 20",
    )
    args = parser.parse_args()

    if args.batch_size < 1:
        raise SystemExit("--batch-size 必须是大于 0 的整数")

    load_env()
    api_key = os.environ.get("BAILIAN_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("BAILIAN_BASE_URL")
    model = os.environ.get("MODEL")
    if not api_key or not model:
        raise SystemExit(".env 中必须配置 BAILIAN_API_KEY（或 OPENAI_API_KEY）和 MODEL")
    prompt = PROMPT_PATH.read_text(encoding="utf-8-sig")
    sources = read_sources(args.source)
    if not sources:
        raise SystemExit(f"没有找到输入记忆：{args.source}")
    processed = read_processed(args.output)
    processed_files = processed.get("files", {})
    pending_sources = [source for source in sources if source["path"] not in processed_files]
    if not pending_sources:
        print(json.dumps({
            "output": str(args.output),
            "source_count": len(sources),
            "pending_count": 0,
            "skipped_count": len(sources),
            "message": "所有 notes 文档都已处理，未调用模型。",
        }, ensure_ascii=False, indent=2))
        return 0
    batch_sources = pending_sources[: args.batch_size]
    existing = read_existing_graph(args.output)
    payload = {
        "source_memories": batch_sources,
        "existing_wiki": existing,
        "output_directory": "notes/graph",
    }
    instruction = (
        f"{prompt}\n\n"
        "请根据以下输入执行内容提取。只输出提示词规定的 JSON 对象，不要输出解释文字。\n\n"
        + json.dumps(payload, ensure_ascii=False)
    )
    client = OpenAI(api_key=api_key, base_url=base_url)
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": instruction}],
        temperature=0.1,
    )
    result = parse_json(response.choices[0].message.content or "{}")
    if result.get("operation") == "error":
        raise SystemExit(json.dumps(result, ensure_ascii=False, indent=2))
    write_result(result, args.output)
    write_processed(args.output, batch_sources, processed)
    print(json.dumps({
        "output": str(args.output),
        "source_count": result.get("source_count", len(batch_sources)),
        "batch_size": len(batch_sources),
        "pending_count": len(pending_sources) - len(batch_sources),
        "skipped_count": len(sources) - len(pending_sources),
        "wiki_count": result.get("wiki_count", len(result.get("wiki_documents", []))),
        "warnings": result.get("warnings", []),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
