"""定义纯文本提示词加载结果的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, slots=True)
class PromptDocument:
    """表示一个已读取的纯文本提示词文件。"""

    name: str
    path: Path
    content: str
    source: Literal["system", "user", "memory"]


@dataclass(frozen=True, slots=True)
class PromptBundle:
    """保存最终系统提示词、加载文档和审计来源路径。"""

    system_prompt: str
    loaded: tuple[PromptDocument, ...] = ()
    sources: tuple[str, ...] = field(default_factory=tuple)
