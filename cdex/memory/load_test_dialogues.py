"""实现 cdex 的 memory/load_test_dialogues.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import argparse
import json
import sqlite3
import uuid
from pathlib import Path

from cdex.paths import MEMORY_DATABASE_PATH, MEMORY_ROOT


DEFAULT_DB = MEMORY_DATABASE_PATH
DEFAULT_INPUT = MEMORY_ROOT / "test_dialogues.jsonl"
PROJECT_ID = "global"
SESSION_ID = "test-memory-dialogues"


def load_records(path: Path) -> list[dict]:
    """加载并返回所需数据。"""
    records = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        for field in ("role", "text", "time_created"):
            if field not in record:
                raise ValueError(f"第 {line_number} 行缺少字段：{field}")
        if record["role"] not in ("user", "assistant"):
            raise ValueError(f"第 {line_number} 行 role 无效：{record['role']}")
        if not str(record["text"]).strip():
            continue
        records.append(record)
    return records


def main() -> None:
    """解析入口参数并执行该模块的主流程。"""
    parser = argparse.ArgumentParser(description="将测试对话导入 memory.db")
    parser.add_argument("-i", "--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("-d", "--database", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    records = load_records(args.input)

    with sqlite3.connect(args.database) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """INSERT OR IGNORE INTO session
            (id, project_id, parent_id, slug, directory, title, version,
             time_created, time_updated, permission)
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, '[]')""",
            (SESSION_ID, PROJECT_ID, "test-memory-dialogues", "", "记忆测试对话", "test", records[0]["time_created"], records[-1]["time_created"]),
        )
        inserted = 0
        for record in records:
            message_id = f"msg_test_{uuid.uuid4().hex}"
            part_id = f"prt_test_{uuid.uuid4().hex}"
            message_data = {
                "role": record["role"],
                "time": {"created": record["time_created"]},
                "agent": "",
                "model": {},
            }
            message_exists = connection.execute(
                "SELECT 1 FROM message WHERE session_id = ? AND time_created = ? AND data = ? LIMIT 1",
                (SESSION_ID, record["time_created"], json.dumps(message_data, ensure_ascii=False, separators=(",", ":"))),
            ).fetchone()
            if message_exists:
                continue
            connection.execute(
                "INSERT INTO message (id, session_id, time_created, time_updated, data) VALUES (?, ?, ?, ?, ?)",
                (message_id, SESSION_ID, record["time_created"], record["time_created"], json.dumps(message_data, ensure_ascii=False, separators=(",", ":"))),
            )
            connection.execute(
                "INSERT INTO part (id, message_id, session_id, time_created, time_updated, data) VALUES (?, ?, ?, ?, ?, ?)",
                (part_id, message_id, SESSION_ID, record["time_created"], record["time_created"], json.dumps({"type": "text", "text": record["text"]}, ensure_ascii=False, separators=(",", ":"))),
            )
            inserted += 1
        connection.execute("UPDATE session SET time_updated = ? WHERE id = ?", (records[-1]["time_created"], SESSION_ID))
    print(f"读取 {len(records)} 条，新增 {inserted} 条；测试会话：{SESSION_ID}")


if __name__ == "__main__":
    main()
