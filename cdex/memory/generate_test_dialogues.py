"""实现 cdex 的 memory/generate_test_dialogues.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from cdex.memory.environment import load_memory_env
from cdex.paths import MEMORY_ROOT

DEFAULT_OUTPUT = MEMORY_ROOT / "test_dialogues.jsonl"


class DialoguePair(BaseModel):
    user: str
    assistant: str


class DialogueBatch(BaseModel):
    dialogues: list[DialoguePair] = Field(description="生成的对话列表")


def load_env() -> None:
    """加载并返回所需数据。"""
    load_memory_env()


def today_start_millis() -> int:
    """实现 today_start_millis 对应的内部处理逻辑。"""
    today = date.today()
    start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    return int(start.timestamp() * 1000)


def build_records(count: int, seed: int, client: ChatOpenAI, model: str) -> list[dict]:
    """构建并返回目标结构。"""
    if count < 1:
        raise ValueError("count 必须大于 0")
    start = today_start_millis()
    records = []
    generator = client.with_structured_output(DialogueBatch)
    batch_size = 20
    while len(records) < count:
        requested_records = min(batch_size, count - len(records))
        requested_pairs = (requested_records + 1) // 2
        prompt = f"""生成 {requested_pairs} 条中文长期记忆测试对话，要求：
1. 每条是一个 JSON 对象，包含 user 和 assistant 两个字段；
2. user 必须表达可在数周或数月后复用的稳定事实、知识背景、行为信号或表达偏好；
3. assistant 必须自然确认或落实该信息，不能只说“好的”；
4. 内容覆盖编程、文档、项目协作、数据处理、隐私和工作习惯，避免重复；
5. 不要生成临时任务、随机 ID、密码、令牌、真实个人敏感信息或寒暄；
6. 按指定的结构化字段返回 dialogues。"""
        generated = generator.invoke(prompt).dialogues
        for item in generated[:requested_pairs]:
            if not item.user or not item.assistant:
                continue
            for role, text in (("user", item.user), ("assistant", item.assistant)):
                timestamp = start + len(records) * 60_000
                records.append({
                    "role": role,
                    "text": str(text).strip(),
                    "time_created": timestamp,
                    "session_id": "", "message_id": "", "part_id": "",
                    "project_id": "", "directory": "", "title": "",
                    "model": "", "agent": "", "metadata": "",
                })
    return records[:count]
    return records


def main() -> None:
    """解析入口参数并执行该模块的主流程。"""
    parser = argparse.ArgumentParser(description="生成记忆模块测试用对话数据")
    parser.add_argument("-n", "--count", type=int, default=100)
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=20261115)
    args = parser.parse_args()

    load_env()
    api_key = os.environ.get("BAILIAN_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("BAILIAN_BASE_URL")
    model = os.environ.get("MODEL")
    if not api_key or not model:
        raise SystemExit(".env 中必须配置 BAILIAN_API_KEY（或 OPENAI_API_KEY）和 MODEL")
    client = ChatOpenAI(model=model, api_key=api_key, base_url=base_url, temperature=0.8)
    records = build_records(args.count, args.seed, client, model)
    if len(records) < args.count:
        raise SystemExit(f"模型只生成了 {len(records)} 条，未写入不完整数据。请重试。")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"已生成 {len(records)} 条对话数据：{args.output}")
    print(f"时间范围：{records[0]['time_created']} - {records[-1]['time_created']}")


if __name__ == "__main__":
    main()
