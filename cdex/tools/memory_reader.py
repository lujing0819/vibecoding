"""提供严格限制在 ~/.cdex/memory 下的长期记忆只读工具。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from cdex.paths import MEMORY_ROOT
from cdex.tools.contracts import result


class MemoryReadInput(BaseModel):
    """定义 MemoryReadInput 的结构化数据契约。"""
    model_config = ConfigDict(extra="forbid")

    path: str = Field(
        min_length=1,
        description="长期记忆相对路径，例如 memory/graph/用户常用编程语言.md",
    )


class MemoryReader:
    """只读访问 ~/.cdex/memory，禁止访问其他用户文件。"""

    def __init__(self, memory_root: str | Path = MEMORY_ROOT) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.memory_root = Path(memory_root).resolve()
        self.user_data_root = self.memory_root.parent

    def read(self, path: str) -> dict[str, Any]:
        """读取、校验并返回目标内容。"""
        try:
            target = self._resolve(path)
            content = target.read_text(encoding="utf-8-sig")
        except ValueError as error:
            return result(status="denied", reason=str(error))
        except (OSError, UnicodeError) as error:
            return result(
                status="failed",
                reason="memory_read_failed",
                detail={"error": str(error)},
            )
        return result(
            status="ok",
            detail={
                "path": target.relative_to(self.user_data_root).as_posix(),
                "content": content,
            },
        )

    def _resolve(self, value: str) -> Path:
        """校验输入路径并解析为安全目标。"""
        normalized = value.strip().replace("\\", "/").lstrip("/")
        if not normalized or ":" in normalized:
            raise ValueError("memory path 必须是 ~/.cdex 下的相对路径")
        candidate = (self.user_data_root / normalized).resolve()
        if candidate != self.memory_root and self.memory_root not in candidate.parents:
            raise ValueError("memory path 超出 ~/.cdex/memory")
        if not candidate.is_file():
            raise ValueError("memory path 不存在或不是文件")
        if candidate.suffix.lower() not in {".md", ".txt", ".json", ".jsonl"}:
            raise ValueError("memory_read 仅允许读取文本记忆文件")
        return candidate


def create_memory_read_tool(memory_root: str | Path = MEMORY_ROOT) -> BaseTool:
    """创建并返回配置完成的对象。"""
    reader = MemoryReader(memory_root)

    @tool("memory_read", args_schema=MemoryReadInput)
    def memory_read(path: str) -> dict[str, Any]:
        """读取本地长期记忆。记忆文件必须使用此工具，不得使用 read_file。"""
        return reader.read(path)

    return memory_read
