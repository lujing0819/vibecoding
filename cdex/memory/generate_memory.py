"""实现 cdex 的 memory/generate_memory.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import json
import hashlib
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from cdex.memory.environment import load_memory_env
from cdex.paths import MEMORY_DATABASE_PATH, MEMORY_ROOT, USER_DATA_ROOT

try:
    from openai import OpenAI
except ImportError as exc:
    raise SystemExit("请先安装依赖：pip install openai") from exc


ROOT = USER_DATA_ROOT
DB_PATH = MEMORY_DATABASE_PATH
PROMPT_PATH = MEMORY_ROOT / "prompts" / "extract_memory_info.md"
NOTES_DIR = MEMORY_ROOT / "notes"
STATE_PATH = MEMORY_ROOT / "state.json"
BATCH_SIZE = 20
MAX_EXISTING_MEMORIES = 50

SQL = """
SELECT
    json_extract(m.data, '$.role') AS role,
    json_extract(p.data, '$.text') AS text,
    m.time_created AS time_created
FROM message AS m
JOIN part AS p
    ON p.message_id = m.id
WHERE json_extract(p.data, '$.type') = 'text'
  AND json_extract(p.data, '$.text') IS NOT NULL
  AND trim(json_extract(p.data, '$.text')) <> ''
ORDER BY m.time_created, p.time_created
"""


def load_env() -> None:
    """加载并返回所需数据。"""
    load_memory_env()


def read_state() -> dict:
    """读取、校验并返回目标内容。"""
    if not STATE_PATH.exists():
        return {"last_time_created": 0, "updated_at": None}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def write_state(last_time_created: int) -> None:
    """写入目标内容并维护相关状态。"""
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "last_time_created": last_time_created,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(STATE_PATH)


def read_rows(last_time_created: int) -> list[dict]:
    """读取、校验并返回目标内容。"""
    with sqlite3.connect(DB_PATH) as connection:
        rows = connection.execute(SQL).fetchall()
    return [
        {"role": role, "text": text, "time_created": time_created}
        for role, text, time_created in rows
        if time_created > last_time_created
    ]


def extract_json(content: str) -> list[dict]:
    """实现 extract_json 对应的内部处理逻辑。"""
    content = content.strip()
    if content.lower() == "invalid":
        return []
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL | re.IGNORECASE)
    if fenced:
        content = fenced.group(1)
    parsed = json.loads(content)
    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        raise ValueError("模型输出必须是 JSON 数组或 Invalid")
    return [item for item in parsed if isinstance(item, dict)]


def safe_name(value: str) -> str:
    """实现 safe_name 对应的内部处理逻辑。"""
    value = re.sub(r"[^\w\-\u4e00-\u9fff]+", "-", value).strip("-")
    return value[:60] or "memory"


def yaml_value(value: object) -> str:
    """实现 yaml_value 对应的内部处理逻辑。"""
    return json.dumps(value, ensure_ascii=False)


def read_existing_memories() -> str:
    """读取、校验并返回目标内容。"""
    if not NOTES_DIR.exists():
        return "无"
    notes = sorted(
        NOTES_DIR.glob("*.md"), key=lambda path: path.stat().st_mtime, reverse=True
    )[:MAX_EXISTING_MEMORIES]
    if not notes:
        return "无"
    entries = []
    for path in notes:
        content = path.read_text(encoding="utf-8").strip()
        entries.append(f"路径：{path.relative_to(ROOT).as_posix()}\n{content}")
    return "\n\n".join(entries)


def write_notes(items: list[dict], batch: list[dict]) -> None:
    """写入目标内容并维护相关状态。"""
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    source_time = max(row["time_created"] for row in batch)
    for item in items:
        required = {"title", "summary", "content", "importance", "sources", "role", "category"}
        if not required.issubset(item):
            continue
        title = str(item["title"]).strip()
        if not title or not str(item["content"]).strip():
            continue
        category = str(item["category"]).strip()
        identity = json.dumps(item, ensure_ascii=False, sort_keys=True)
        suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:6]
        body = (
            "---\n"
            f"title: {yaml_value(title)}\n"
            f"summary: {yaml_value(item['summary'])}\n"
            f"category: {yaml_value(category)}\n"
            f"importance: {int(item['importance'])}\n"
            f"role: {yaml_value(item['role'])}\n"
            f"sources: {yaml_value(item['sources'])}\n"
            f"tags: {yaml_value(['memory', category])}\n"
            f"source_time_created: {source_time}\n"
            f"generated_at: {yaml_value(datetime.now(timezone.utc).isoformat())}\n"
            "---\n\n"
            f"# {title}\n\n"
            f"{str(item['content']).strip()}\n"
        )
        path = NOTES_DIR / f"{safe_name(title)}-{suffix}.md"
        path.write_text(body, encoding="utf-8")


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    load_env()
    api_key = os.environ.get("BAILIAN_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("BAILIAN_BASE_URL")
    model = os.environ.get("MODEL")
    if not api_key or not model:
        raise SystemExit(".env 中必须配置 BAILIAN_API_KEY（或 OPENAI_API_KEY）和 MODEL")

    state = read_state()
    rows = read_rows(int(state.get("last_time_created", 0)))
    if not rows:
        print("没有发现新的文本数据。")
        return 0

    prompt_template = PROMPT_PATH.read_text(encoding="utf-8-sig")
    client = OpenAI(api_key=api_key, base_url=base_url)
    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start : start + BATCH_SIZE]
        dialogue = "\n".join(
            f"[{row['time_created']}] {row['role']}: {row['text']}" for row in batch
        )
        existing_memories = read_existing_memories()
        instruction = (
            f"{prompt_template}\n\n"
            "## 本次输出协议\n\n"
            "只输出 JSON 数组，不要输出 Markdown 代码围栏或解释文字；如果没有可保存的长期记忆，"
            "只输出 Invalid。数组中每个对象必须包含 title、summary、content、importance、"
            "sources、role、category。category 必须是提示词规定的四类之一。\n\n"
            f"## 已有记忆\n\n{existing_memories}\n\n"
            f"## 待提取的对话数据\n\n{dialogue}"
        )
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": instruction}],
            temperature=0.1,
        )
        content = response.choices[0].message.content or "Invalid"
        items = extract_json(content)
        write_notes(items, batch)
        write_state(max(row["time_created"] for row in batch))
        print(f"已处理 {start + len(batch)}/{len(rows)} 条文本，生成 {len(items)} 条候选记忆。")
        time.sleep(0.1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
