"""实现 cdex 的 memory/audit_memory_graph.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from cdex.memory.environment import load_memory_env
from cdex.paths import MEMORY_DATABASE_PATH, MEMORY_ROOT, USER_DATA_ROOT

# OpenAI SDK 用于调用 .env 中配置的 OpenAI 兼容模型服务。
try:
    from openai import OpenAI
except ImportError as exc:
    raise SystemExit("请先安装依赖：pip install openai") from exc


# 项目根目录，即当前脚本所在目录。
ROOT = USER_DATA_ROOT
# 默认的 OpenCode SQLite 数据库路径。
DB_PATH = MEMORY_DATABASE_PATH
# 默认需要核验的 Wiki Graph 目录。
GRAPH_DIR = MEMORY_ROOT / "graph"
# 审计状态文件，用于跳过内容未变化且已经核验过的 Wiki。
STATE_PATH = GRAPH_DIR / ".audit_state.json"
# 从 Graph Markdown 中提取 memory/notes/*.md 来源路径。
SOURCE_PATTERN = re.compile(r"memory/notes/[^\s`\]\"']+\.md")
# 从 Notes frontmatter 中提取记忆生成批次的终点时间戳。
TIME_PATTERN = re.compile(r"^source_time_created:\s*(\d+)\s*$", re.MULTILINE)

# 从记忆生成批次终点向前读取最多 20 条有效文本。
# 这里不能只查询等于终点的记录，因为一条 Note 可能由整个批次提炼而来。
RAW_SQL = """
SELECT
    json_extract(m.data, '$.role') AS role,
    json_extract(p.data, '$.text') AS text,
    m.time_created AS time_created,
    m.id AS message_id,
    p.id AS part_id
FROM message AS m
JOIN part AS p ON p.message_id = m.id
WHERE json_extract(p.data, '$.type') = 'text'
  AND json_extract(p.data, '$.text') IS NOT NULL
  AND trim(json_extract(p.data, '$.text')) <> ''
  AND m.time_created <= ?
ORDER BY m.time_created DESC, p.time_created DESC, p.id DESC
LIMIT 20
"""


def load_env() -> None:
    """读取项目 .env，并将尚未存在的配置写入当前进程环境变量。"""
    # 所有记忆脚本统一读取 ~/.cdex/.env，避免各脚本相对路径不一致。
    load_memory_env()


def sha256(text: str) -> str:
    """返回文本 UTF-8 字节的 SHA-256，用于识别 Wiki 内容是否变化。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_state() -> dict:
    """读取上次审计状态；文件缺失或损坏时返回空状态。"""
    # 首次运行时尚不存在状态文件。
    if not STATE_PATH.exists():
        return {"files": {}}
    try:
        # 状态文件必须是 UTF-8 JSON。
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    # IO 错误或非法 JSON 不阻断审计，改为重新核验全部文件。
    except (OSError, json.JSONDecodeError):
        return {"files": {}}
    # 防止 JSON 顶层被意外写成数组、字符串等类型。
    return state if isinstance(state, dict) else {"files": {}}


def write_state(state: dict) -> None:
    """通过临时文件原子更新审计状态，避免中断造成半写文件。"""
    # 确保 Graph 目录存在。
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    # 临时文件与目标文件位于同一目录，便于原子替换。
    temporary = STATE_PATH.with_suffix(".tmp")
    # ensure_ascii=False 保留中文，indent=2 便于人工检查。
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    # replace 在同一文件系统内原子覆盖正式状态文件。
    temporary.replace(STATE_PATH)


def source_notes(graph_content: str) -> list[Path]:
    """从一个 Graph 文档中提取、去重并验证实际存在的来源 Notes。"""
    # 保存最终通过安全检查的绝对路径。
    paths = []
    # dict.fromkeys 保持原出现顺序的同时完成路径去重。
    for relative in dict.fromkeys(SOURCE_PATTERN.findall(graph_content)):
        # 将 Markdown 中的相对路径解析为规范绝对路径。
        path = (ROOT / relative).resolve()
        # 拒绝项目目录之外的路径，并忽略已经不存在的来源文件。
        if ROOT.resolve() not in path.parents or not path.exists():
            continue
        # 路径安全且文件存在，加入来源列表。
        paths.append(path)
    return paths


def raw_records(connection: sqlite3.Connection, notes: list[Path]) -> list[dict]:
    """根据 Notes 的批次终点，从数据库还原用于核验的原始对话文本。"""
    # 汇总所有来源 Note 对应的数据库记录。
    records = []
    # 同一批次可能被多个 Note 引用，用消息和 Part ID 防止重复提交给模型。
    seen = set()
    # 逐个处理 Graph 引用的来源 Note。
    for note in notes:
        # 读取 Note frontmatter 和正文。
        content = note.read_text(encoding="utf-8-sig")
        # 一个文件理论上只有一个终点，但支持意外出现多个时间字段。
        timestamps = [int(value) for value in TIME_PATTERN.findall(content)]
        # 每个终点分别回查对应的原始对话批次。
        for timestamp in timestamps:
            # SQL 返回倒序的最近 20 条，以便 LIMIT 截取正确的时间窗口。
            rows = list(connection.execute(RAW_SQL, (timestamp,)))
            # 再反转为自然时间顺序，方便模型理解对话上下文。
            for role, text, created, message_id, part_id in reversed(rows):
                # message_id 与 part_id 共同唯一标识一个文本片段。
                identity = (message_id, part_id)
                # 已经收集过的原文不再重复添加。
                if identity in seen:
                    continue
                # 记录已处理的数据库身份。
                seen.add(identity)
                # 保存核验所需字段以及对应来源 Note。
                records.append({
                    "source_note": note.relative_to(ROOT).as_posix(),
                    "role": role,
                    "text": text,
                    "time_created": created,
                    "message_id": message_id,
                    "part_id": part_id,
                })
    return records


def parse_response(content: str) -> dict:
    """解析并校验模型返回的审计 JSON。"""
    # 移除模型输出前后的空白字符。
    content = content.strip()
    # 兼容模型偶尔包裹的 Markdown JSON 代码块。
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL | re.IGNORECASE)
    if fenced:
        # 只保留代码块内部的 JSON 正文。
        content = fenced.group(1).strip()
    # JSON 语法错误直接抛出，避免错误结果写入 Graph。
    result = json.loads(content)
    # 只接受约定的对象结构和三种状态。
    if not isinstance(result, dict) or result.get("status") not in {"consistent", "corrected", "insufficient"}:
        raise ValueError("模型返回格式无效")
    return result


def audit_prompt(graph_path: Path, graph_content: str, notes: list[Path], records: list[dict]) -> str:
    """组合 Graph、来源 Notes 和数据库原文，生成单文件事实核验提示词。"""
    # 把来源 Note 的路径与完整内容一并交给模型。
    note_payload = [
        {
            "path": path.relative_to(ROOT).as_posix(),
            "content": path.read_text(encoding="utf-8-sig"),
        }
        for path in notes
    ]
    # Graph 是待核验对象；数据库记录是最高优先级证据。
    payload = {
        "graph_path": graph_path.relative_to(ROOT).as_posix(),
        "graph_markdown": graph_content,
        "source_notes": note_payload,
        "database_records": records,
    }
    # 固定核验规则，避免模型进行无依据扩写或风格性重写。
    return """你是长期记忆事实核验器。请用 database_records 中的数据库原始文本核验 graph_markdown。

事实优先级：数据库原始文本 > Notes 提炼内容 > Graph 归纳内容。

规则：
1. 只修正与数据库原始文本明确矛盾、过度推断或来源不支持的内容。
2. 保留正确内容、Markdown 结构、来源路径和有效 Wiki 链接。
3. 不得根据常识补充数据库未提供的事实，不得编造来源。
4. 若原始数据足够且无矛盾，status 为 consistent。
5. 若有矛盾，status 为 corrected，并在 corrected_markdown 返回修正后的完整 Markdown。
6. 若无法定位原始数据或证据不足，status 为 insufficient，不修改文件。
7. 只输出 JSON，不要代码围栏或解释文字。

输出格式：
{"status":"consistent|corrected|insufficient","reason":"简要原因","corrected_markdown":"仅 corrected 时填写完整 Markdown，否则为空字符串"}

输入：
""" + json.dumps(payload, ensure_ascii=False)


def main() -> int:
    """解析参数，逐个核验 Wiki，必要时修正并记录审计状态。"""
    # 定义命令行入口及用途说明。
    parser = argparse.ArgumentParser(description="使用数据库原文逐个核验并修正记忆 Wiki")
    # 允许覆盖默认 Graph 目录，便于测试其他数据集。
    parser.add_argument("--graph", type=Path, default=GRAPH_DIR)
    # 允许显式指定其他 SQLite 数据库。
    parser.add_argument("--database", type=Path, default=DB_PATH)
    # force 忽略状态文件，对内容未变化的 Wiki 也重新核验。
    parser.add_argument("--force", action="store_true", help="重新核验未变化的 Wiki")
    # dry-run 调用模型并输出结果，但不修改 Wiki 和审计状态。
    parser.add_argument("--dry-run", action="store_true", help="只核验，不覆盖 Wiki")
    # 将命令行字符串转换为上述配置对象。
    args = parser.parse_args()

    # 载入模型 API 配置。
    load_env()
    # 百炼和标准 OpenAI Key 二选一，优先使用百炼配置名。
    api_key = os.environ.get("BAILIAN_API_KEY") or os.environ.get("OPENAI_API_KEY")
    # OpenAI 兼容接口地址，例如百炼 compatible-mode 地址。
    base_url = os.environ.get("BAILIAN_BASE_URL")
    # 实际执行核验的模型名称。
    model = os.environ.get("MODEL")
    # Key 和模型缺失时无法继续，立即给出明确错误。
    if not api_key or not model:
        raise SystemExit(".env 中必须配置 BAILIAN_API_KEY（或 OPENAI_API_KEY）和 MODEL")

    # 按文件名稳定排序，并排除聚合摘要和旧索引文件。
    graph_files = sorted(
        path for path in args.graph.glob("*.md")
        if path.name not in {"agent_memory_summary.md", "index.md"}
    )
    # 读取历史审计结果，用于增量跳过。
    state = read_state()
    # 初始化 OpenAI 兼容客户端。
    client = OpenAI(api_key=api_key, base_url=base_url)
    # 统计各类处理结果，最后统一输出。
    counts = {"consistent": 0, "corrected": 0, "insufficient": 0, "skipped": 0}

    # 在整个审计周期内复用同一个只读查询连接。
    with sqlite3.connect(args.database) as connection:
        # 每次只核验一个 Graph 文件，控制上下文规模并隔离修改。
        for graph_path in graph_files:
            # 读取当前 Wiki 的完整 Markdown。
            content = graph_path.read_text(encoding="utf-8-sig")
            # 计算修改前哈希，用于判断是否需要重复核验。
            digest = sha256(content)
            # 状态文件统一使用相对项目根目录的 POSIX 路径。
            relative = graph_path.relative_to(ROOT).as_posix()
            # 非强制模式下，哈希相同表示该版本已经核验过。
            if not args.force and state.get("files", {}).get(relative, {}).get("sha256") == digest:
                counts["skipped"] += 1
                continue
            # 沿 Graph 中的引用定位来源 Notes。
            notes = source_notes(content)
            # 再通过 Notes 的时间终点回查数据库原文。
            records = raw_records(connection, notes)
            # 任一追溯环节缺失都不能安全判断事实，因此不调用模型修改。
            if not notes or not records:
                result = {"status": "insufficient", "reason": "未找到来源 Notes 或数据库原文", "corrected_markdown": ""}
            else:
                # 将单个 Wiki、来源 Notes 和数据库证据提交给模型核验。
                response = client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": audit_prompt(graph_path, content, notes, records)}],
                    temperature=0,
                )
                # 解析第一条模型回复；空回复按非法空对象处理。
                result = parse_response(response.choices[0].message.content or "{}")

            # 获取模型判定状态。
            status = result["status"]
            # 只有明确需要修正且不是 dry-run 时才覆盖文件。
            if status == "corrected" and not args.dry_run:
                # 修正文档必须是完整 Markdown，而不是 diff 或片段。
                corrected = result.get("corrected_markdown", "").strip()
                # 防止模型只给状态却没有正文，避免清空原文件。
                if not corrected:
                    raise ValueError(f"{relative} 标记为 corrected，但没有返回修正文档")
                # 先写同目录临时文件。
                temporary = graph_path.with_suffix(".tmp")
                # 统一保证文件末尾有一个换行。
                temporary.write_text(corrected + "\n", encoding="utf-8")
                # 原子替换正式 Wiki。
                temporary.replace(graph_path)
                # 状态中记录修正后内容的哈希，而不是旧内容哈希。
                digest = sha256(corrected + "\n")
            # 累加当前状态计数。
            counts[status] += 1
            # 更新当前 Wiki 的审计详情。
            state.setdefault("files", {})[relative] = {
                "sha256": digest,
                "status": status,
                "reason": result.get("reason", ""),
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
            # dry-run 不留下任何持久化审计状态。
            if not args.dry_run:
                write_state(state)
            # 实时输出单文件结果，便于定位异常。
            print(f"{relative}: {status} - {result.get('reason', '')}")

    # 输出本次运行的汇总统计。
    print(json.dumps(counts, ensure_ascii=False, indent=2))
    # 返回 0 表示程序正常完成。
    return 0


if __name__ == "__main__":
    # 仅直接执行脚本时启动；被其他模块导入时不自动运行。
    raise SystemExit(main())
