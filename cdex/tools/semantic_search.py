"""对工作区文本建立分块向量索引并执行语义检索。"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from cdex.tools.contracts import result


Embedder = Callable[[Sequence[str]], Sequence[Sequence[float]]]
TEXT_SUFFIXES = {
    ".c", ".cpp", ".css", ".go", ".h", ".html", ".java", ".js", ".json",
    ".jsx", ".md", ".py", ".rs", ".sh", ".toml", ".ts", ".tsx", ".txt",
    ".yaml", ".yml",
}
IGNORED_PARTS = {".git", ".pytest_cache", ".venv", "node_modules", "__pycache__"}


class VectorUnavailableError(RuntimeError):
    """表示 VectorUnavailableError 对应的领域错误。"""
    pass


class SemanticSearchInput(BaseModel):
    """定义 SemanticSearchInput 的结构化数据契约。"""
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    path: str = "."
    top_k: int = Field(default=5, ge=1, le=20)


@dataclass(frozen=True, slots=True)
class Chunk:
    """封装 Chunk 相关状态与操作。"""
    path: str
    start_line: int
    end_line: int
    text: str
    vector: Sequence[float]


class SemanticSearchService:
    """封装 SemanticSearchService 相关状态与操作。"""
    def __init__(
        self,
        project_root: str | Path,
        embedder: Embedder | None = None,
        *,
        chunk_lines: int = 80,
        max_files: int = 500,
    ) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.project_root = Path(project_root).resolve()
        self.embedder = embedder
        self.chunk_lines = chunk_lines
        self.max_files = max_files
        self._index: dict[Path, tuple[int, list[Chunk]]] = {}

    def search(self, request: SemanticSearchInput) -> dict[str, Any]:
        """根据查询条件检索并返回匹配结果。"""
        if self.embedder is None:
            return result(status="unavailable", reason="vector_unavailable")
        try:
            target = self._resolve(request.path)
            chunks = self._chunks_for(target)
        except VectorUnavailableError as error:
            return result(status="unavailable", reason="vector_unavailable", detail={"error": str(error)})
        except (OSError, UnicodeError, ValueError, IndexError) as error:
            return result(status="failed", reason="semantic_index_failed", detail={"error": str(error)})
        try:
            query_vector = list(self.embedder([request.query]))[0]
        except Exception as error:
            return result(status="unavailable", reason="vector_unavailable", detail={"error": str(error)})

        ranked = sorted(
            ((self._cosine(query_vector, chunk.vector), chunk) for chunk in chunks),
            key=lambda pair: pair[0],
            reverse=True,
        )[: request.top_k]
        matches = [
            {
                "path": chunk.path,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "score": round(score, 6),
                "text": chunk.text,
                "citation": f"{chunk.path}:L{chunk.start_line}-L{chunk.end_line}",
            }
            for score, chunk in ranked
        ]
        return result(status="ok", detail={"query": request.query, "matches": matches})

    def _resolve(self, value: str) -> Path:
        """校验输入路径并解析为安全目标。"""
        path = (self.project_root / value).resolve()
        if path != self.project_root and self.project_root not in path.parents:
            raise ValueError("path_outside_project")
        if not path.exists():
            raise ValueError("path_not_found")
        return path

    def _chunks_for(self, target: Path) -> list[Chunk]:
        """实现 chunks_for 对应的内部处理逻辑。"""
        files = [target] if target.is_file() else list(self._text_files(target))
        chunks: list[Chunk] = []
        for path in files[: self.max_files]:
            modified = path.stat().st_mtime_ns
            cached = self._index.get(path)
            if cached and cached[0] == modified:
                chunks.extend(cached[1])
                continue
            indexed = self._index_file(path)
            self._index[path] = (modified, indexed)
            chunks.extend(indexed)
        return chunks

    def _text_files(self, root: Path) -> Iterable[Path]:
        """实现 text_files 对应的内部处理逻辑。"""
        for path in root.rglob("*"):
            if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES:
                if not any(part in IGNORED_PARTS for part in path.parts):
                    yield path

    def _index_file(self, path: Path) -> list[Chunk]:
        """实现 index_file 对应的内部处理逻辑。"""
        lines = path.read_text(encoding="utf-8").splitlines()
        raw_chunks = []
        for offset in range(0, len(lines), self.chunk_lines):
            text = "\n".join(lines[offset : offset + self.chunk_lines])
            if text.strip():
                raw_chunks.append((offset + 1, min(offset + self.chunk_lines, len(lines)), text))
        try:
            vectors = self.embedder([item[2] for item in raw_chunks]) if raw_chunks else []
        except Exception as error:
            raise VectorUnavailableError(str(error)) from error
        relative = path.relative_to(self.project_root).as_posix()
        return [
            Chunk(relative, start, end, text, vector)
            for (start, end, text), vector in zip(raw_chunks, vectors, strict=True)
        ]

    @staticmethod
    def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
        """实现 cosine 对应的内部处理逻辑。"""
        if len(left) != len(right):
            raise ValueError("embedding_dimension_mismatch")
        denominator = math.sqrt(sum(x * x for x in left)) * math.sqrt(sum(x * x for x in right))
        return sum(x * y for x, y in zip(left, right, strict=True)) / denominator if denominator else 0.0


def create_semantic_search_tool(service: SemanticSearchService) -> BaseTool:
    """创建绑定指定语义检索服务的 LangChain 工具。"""

    @tool(args_schema=SemanticSearchInput)
    def semantic_search(query: str, path: str = ".", top_k: int = 5) -> dict[str, Any]:
        """按含义检索项目文本；结果包含文件、行号和 citation。向量服务不可用时会明确降级。"""
        return service.search(SemanticSearchInput(query=query, path=path, top_k=top_k))

    return semantic_search

