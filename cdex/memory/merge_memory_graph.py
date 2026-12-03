"""实现 cdex 的 memory/merge_memory_graph.py 模块职责，并保持其对外接口集中可测试。"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from cdex.memory.environment import load_memory_env
from cdex.paths import MEMORY_ROOT, USER_DATA_ROOT

ROOT = USER_DATA_ROOT
GRAPH_DIR = MEMORY_ROOT / "graph"
MEMORY_PROMPT_PATH = MEMORY_ROOT / "memory_prompt.md"
EXCLUDED_FILES = {"agent_memory_summary.md", "index.md"}


class CandidateGroups(BaseModel):
    groups: list[list[str]] = Field(description="可能合并的 Wiki 路径分组；没有候选则为空列表")


class MergeDecision(BaseModel):
    merge: bool
    reason: str
    new_path: str = ""
    markdown: str = ""


def load_env() -> None:
    """加载并返回所需数据。"""
    load_memory_env()


def graph_files(graph_dir: Path) -> dict[str, Path]:
    """实现 graph_files 对应的内部处理逻辑。"""
    return {
        path.relative_to(ROOT).as_posix(): path
        for path in sorted(graph_dir.glob("*.md"))
        if path.name not in EXCLUDED_FILES
    }


def candidate_groups(client: ChatOpenAI, model: str, memory_prompt: str, paths: list[str]) -> list[list[str]]:
    """实现 candidate_groups 对应的内部处理逻辑。"""
    prompt = f"""你是 Markdown 记忆 Wiki 的重复主题发现器。
根据 memory_prompt 中的路由摘要，找出主题高度重叠、边界难以区分、可能适合合并的 Wiki 文件。

规则：
1. 只提名可能合并的文件，不在此阶段判断必须合并。
2. 每组至少两个不同文件；同一文件不能在多组出现。
3. 只有宽泛相关但主题边界清晰的文件不要提名。
4. 只能使用 available_paths 中的完整路径。
5. 按结构化字段返回候选组；没有候选则返回空 groups。

available_paths:
{json.dumps(paths, ensure_ascii=False)}

memory_prompt:
{memory_prompt}
"""
    value = client.with_structured_output(CandidateGroups).invoke(prompt).groups
    available = set(paths)
    groups = []
    used = set()
    for group in value:
        if not isinstance(group, list):
            continue
        cleaned = list(dict.fromkeys(path for path in group if path in available))
        if len(cleaned) >= 2 and not used.intersection(cleaned):
            groups.append(cleaned)
            used.update(cleaned)
    return groups


def compare_group(client: ChatOpenAI, model: str, group: list[str], files: dict[str, Path]) -> dict:
    """实现 compare_group 对应的内部处理逻辑。"""
    documents = [
        {"path": path, "markdown": files[path].read_text(encoding="utf-8-sig")}
        for path in group
    ]
    prompt = f"""你是长期记忆 Wiki 合并审查器。比较以下完整文档，判断它们是否应合并。

只有满足以下条件才合并：主题实质重叠，合并后边界更清晰且不会丢失重要事实、限制、来源或关联。
仅仅相关、互相引用或同属一个大类，不足以合并。

若不合并，merge 为 false 并填写 reason；若合并，merge 为 true，填写 reason、new_path 和 markdown。

合并文档要求：
- 保留所有有效 source_notes、related_wiki、正文事实和限定条件；
- 去重但不改变事实；
- source_notes 使用原路径；
- related_wiki 不得引用本组即将删除的旧文件；
- new_path 不得与组外已有文件冲突；
- 文件名不含时间戳或随机 ID；
- 按结构化字段返回审查结果。

documents:
{json.dumps(documents, ensure_ascii=False)}
"""
    return client.with_structured_output(MergeDecision).invoke(prompt).model_dump()


def safe_new_path(graph_dir: Path, relative: str, old_paths: set[Path]) -> Path:
    """实现 safe_new_path 对应的内部处理逻辑。"""
    normalized = Path(relative.replace("/", os.sep))
    if normalized.is_absolute() or ".." in normalized.parts or normalized.suffix != ".md":
        raise ValueError(f"不安全的新路径：{relative}")
    target = graph_dir / normalized.name
    if target.exists() and target not in old_paths:
        raise ValueError(f"新路径与组外文件冲突：{relative}")
    return target


def rebuild_memory_prompt(client: ChatOpenAI, model: str, files: dict[str, Path]) -> str:
    """实现 rebuild_memory_prompt 对应的内部处理逻辑。"""
    summaries = [
        {"path": path, "markdown": file.read_text(encoding="utf-8-sig")}
        for path, file in sorted(files.items())
    ]
    prompt = f"""根据以下 Wiki 文件重新生成可直接注入其他 Agent 的纯记忆路由提示词。

要求：
1. 不要 YAML frontmatter，不要标题，不要解释生成过程。
2. 开头说明：处理请求前先判断是否命中记忆主题，命中时读取对应文件，不命中时不读取。
3. 使用“当请求涉及……时，读取 `完整路径`”的简洁路由规则，覆盖全部文件。
4. 不在提示词里泄露具体事实，只描述主题和触发条件；具体事实必须读取文件。
5. 结尾要求以 Wiki 正文为准，必要时继续读取关联 Wiki 或来源文档，不得凭路由描述猜测事实。
6. 只输出 Markdown 纯文本。

Wiki 文件：
{json.dumps(summaries, ensure_ascii=False)}
"""
    response = client.invoke(prompt)
    content = (response.content or "").strip()
    if not content:
        raise ValueError("模型未返回 memory_prompt 内容")
    return content


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    parser = argparse.ArgumentParser(description="识别并合并重复的记忆 Wiki")
    parser.add_argument("--graph", type=Path, default=GRAPH_DIR)
    parser.add_argument("--prompt", type=Path, default=MEMORY_PROMPT_PATH)
    parser.add_argument("--dry-run", action="store_true", help="只识别和比较，不写入或删除文件")
    args = parser.parse_args()

    load_env()
    api_key = os.environ.get("BAILIAN_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("BAILIAN_BASE_URL")
    model = os.environ.get("MODEL")
    if not api_key or not model:
        raise SystemExit(".env 中必须配置 BAILIAN_API_KEY（或 OPENAI_API_KEY）和 MODEL")
    if not args.prompt.exists():
        raise SystemExit(f"memory_prompt 不存在：{args.prompt}")

    client = ChatOpenAI(model=model, api_key=api_key, base_url=base_url, temperature=0)
    files = graph_files(args.graph)
    groups = candidate_groups(
        client, model, args.prompt.read_text(encoding="utf-8-sig"), list(files)
    )
    print("候选组：" + json.dumps(groups, ensure_ascii=False))
    merged = []

    for group in groups:
        result = compare_group(client, model, group, files)
        print(json.dumps({"group": group, **result}, ensure_ascii=False))
        if not result["merge"] or args.dry_run:
            continue
        old_paths = {files[path] for path in group}
        target = safe_new_path(args.graph, result["new_path"], old_paths)
        markdown = result.get("markdown", "").strip()
        if not markdown:
            raise ValueError("模型决定合并，但没有返回新文档")

        temporary = target.with_suffix(".tmp")
        temporary.write_text(markdown + "\n", encoding="utf-8")
        temporary.replace(target)
        for old in old_paths:
            if old != target:
                old.unlink()
        merged.append({"old": group, "new": target.relative_to(ROOT).as_posix()})
        files = graph_files(args.graph)

    if merged and not args.dry_run:
        prompt_content = rebuild_memory_prompt(client, model, graph_files(args.graph))
        temporary = args.prompt.with_suffix(".tmp")
        temporary.write_text(prompt_content + "\n", encoding="utf-8")
        temporary.replace(args.prompt)

    print(json.dumps({"candidate_groups": len(groups), "merged": merged}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
