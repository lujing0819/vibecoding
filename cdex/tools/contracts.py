"""定义工具统一返回结构和结果构造函数。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


ToolStatus = Literal["ok", "failed", "unavailable", "denied", "timeout"]


class ToolResult(BaseModel):
    """定义 ToolResult 的结构化数据契约。"""
    model_config = ConfigDict(extra="forbid")

    status: ToolStatus
    reason: str = ""
    retryable: bool = False
    detail: dict[str, Any] = Field(default_factory=dict)


def result(
    status: ToolStatus,
    *,
    reason: str = "",
    retryable: bool = False,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """实现 result 对应的内部处理逻辑。"""
    return ToolResult(
        status=status,
        reason=reason,
        retryable=retryable,
        detail=detail or {},
    ).model_dump(mode="json")

