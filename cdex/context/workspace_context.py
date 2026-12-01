"""在每次模型调用前注入最新 workspace 文件摘要。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage

from cdex.workspace_summary import build_workspace_summary


class DynamicWorkspaceContextMiddleware(AgentMiddleware):
    """动态构建 workspace 摘要，仅修改当前模型请求。"""

    def __init__(self, project_root: str | Path) -> None:
        self.project_root = Path(project_root).resolve()

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        return handler(self._with_workspace_summary(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(self._with_workspace_summary(request))

    def _with_workspace_summary(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        try:
            summary = build_workspace_summary(self.project_root)
        except Exception:
            return request
        base_content = request.system_message.content if request.system_message else ""
        if not isinstance(base_content, str):
            base_content = str(base_content)
        content = f"{base_content.rstrip()}\n\n{summary}" if base_content else summary
        return request.override(system_message=SystemMessage(content=content))
