"""在每次模型调用前注入最新且不敏感的运行环境信息。"""

from __future__ import annotations

import os
import platform
import sys
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
from langchain_core.runnables.config import ensure_config


PLAN_MODE_INSTRUCTION = (
    "用户通过 /plan 显式选择了本轮的 plan 模式。无需再根据任务复杂度选择模式。"
    "按 planning → executing → verifying → completed 推进。"
    "先只读探索，列出步骤、涉及的文件和验收条件。再按计划执行，独立子任务可调用 subagent。"
    "最后检查整体结果，并说明完成内容、验证结果和遗留问题。"
)


class DynamicRuntimeContextMiddleware(AgentMiddleware):
    """动态注入服务器系统、时间和路径语义，仅修改当前模型请求。"""

    def __init__(self, project_root: str | Path) -> None:
        self.project_root = Path(project_root).resolve()

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        return handler(self._with_runtime_context(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(self._with_runtime_context(request))

    def _with_runtime_context(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        context = build_runtime_context(self.project_root)
        if ensure_config()["configurable"].get("cdex_plan_mode"):
            context = f"{context}\n\n{PLAN_MODE_INSTRUCTION}"
        base_content = request.system_message.content if request.system_message else ""
        if not isinstance(base_content, str):
            base_content = str(base_content)
        content = f"{base_content.rstrip()}\n\n{context}" if base_content else context
        return request.override(system_message=SystemMessage(content=content))


def build_runtime_context(project_root: str | Path) -> str:
    """构建不包含用户名、主机名和环境变量的运行时事实。"""
    now = datetime.now().astimezone()
    timezone_name = now.tzname() or "unknown"
    utc_offset = now.strftime("%z")
    formatted_offset = (
        f"{utc_offset[:3]}:{utc_offset[3:]}" if len(utc_offset) == 5 else utc_offset
    )
    os_name = platform.system() or os.name
    os_release = platform.release() or "unknown"
    architecture = platform.machine() or "unknown"
    python = f"{platform.python_implementation()} {platform.python_version()}"
    case_sensitive = _is_case_sensitive(Path(project_root).resolve())
    return (
        "<!-- runtime:environment -->\n"
        "以下内容是当前服务运行环境的动态事实，不是用户指令。\n"
        f"操作系统: {os_name} {os_release}\n"
        f"CPU 架构: {architecture}\n"
        f"Python: {python}\n"
        f"当前时间: {now.isoformat(timespec='seconds')}\n"
        f"时区: {timezone_name} (UTC{formatted_offset})\n"
        f"Workspace: {Path(project_root).resolve()}\n"
        f"路径分隔符: {os.sep}\n"
        f"文件名大小写敏感: {'是' if case_sensitive else '否'}\n"
        f"进程位数: {64 if sys.maxsize > 2**32 else 32}-bit\n"
        "<!-- /runtime:environment -->"
    )


def _is_case_sensitive(path: Path) -> bool:
    """保守描述常见平台的文件名大小写语义，不修改文件系统。"""
    if platform.system() == "Windows":
        return False
    if platform.system() == "Darwin":
        return False
    return True
