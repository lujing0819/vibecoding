"""创建供主 Agent 调用的独立技能执行工具。"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from deepagents import create_deep_agent
from deepagents.middleware.skills import _parse_skill_metadata
from langchain_core.tools import BaseTool, StructuredTool

from cdex.events import EventDispatcher
from cdex.tools.agent_stream import stream_sub_agent
from cdex.tools.subagent import SUBAGENT_SYSTEM_PROMPT, SubagentResult


def create_run_skill_tool(
    model: Any,
    backend: Any,
    *,
    skill_roots: Sequence[Path],
    skill_sources: Sequence[str] = (),
    tools: Sequence[BaseTool] = (),
    event_dispatcher: EventDispatcher | None = None,
    agent_factory: Callable[..., Any] = create_deep_agent,
    middleware: Sequence[Any] = (),
) -> BaseTool:
    """在一次性子 Agent 中执行技能，主会话只接收结构化结果。"""

    def run_skill(skill_name: str, task: str) -> str:
        """按名称执行已加载技能，不向主 Agent 返回技能正文。"""
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", skill_name) or len(skill_name) > 64:
            raise ValueError("无效的 skill 名称")
        if not task.strip():
            raise ValueError("task 不能为空")
        selected: tuple[str, str] | None = None
        for index, root in enumerate(skill_roots):
            path = root / skill_name / "SKILL.md"
            if not path.is_file() or path.stat().st_size > 10_000_000:
                continue
            content = path.read_text(encoding="utf-8")
            metadata = _parse_skill_metadata(content, str(path), skill_name)
            if metadata is not None:
                source = skill_sources[index] if index < len(skill_sources) else str(root)
                selected = f"{source.rstrip('/')}/{skill_name}", content
        if selected is None:
            raise ValueError(f"未找到可用的 skill：{skill_name}")
        skill_directory, content = selected
        body = re.sub(r"\A---\r?\n.*?\r?\n---\r?\n", "", content, count=1, flags=re.DOTALL)
        graph = agent_factory(
            model=model,
            tools=list(tools),
            system_prompt=SUBAGENT_SYSTEM_PROMPT + "\n执行任务时遵循提供的 skill。最终回复只报告执行结果，不复述 skill 正文。",
            backend=backend,
            response_format=SubagentResult,
            name="cdex-skill-agent",
            middleware=list(middleware),
        )
        result = stream_sub_agent(
            graph,
            f"<skill name=\"{skill_name}\" directory=\"{skill_directory}\">\n{body}\n</skill>\n\n任务：{task.strip()}",
            event_dispatcher,
        )
        structured = result.get("structured_response")
        if structured is None:
            raise RuntimeError("skill Agent 未返回符合 SubagentResult 的结构化结果")
        value = structured if isinstance(structured, SubagentResult) else SubagentResult.model_validate(structured)
        files = "、".join(value.changed_files) or "无"
        unresolved = "；".join(value.unresolved) or "无"
        return (
            f"完成内容：{value.completed}\n"
            f"改动文件：{files}\n"
            f"验证结果：{value.verification}\n"
            f"未解决问题：{unresolved}"
        )

    return StructuredTool.from_function(
        func=run_skill,
        name="run_skill",
        description="根据已加载技能的名称执行任务。skill_name 为技能名称，task 为具体任务；技能正文只进入一次性子 Agent，主 Agent 仅获得执行结果。",
    )
