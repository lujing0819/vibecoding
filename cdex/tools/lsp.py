"""封装 scubalspy 语言服务器能力，提供定义、引用和调用层次工具。"""

from __future__ import annotations

import json
import io
import tokenize
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlparse

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scubalspy import SyncLanguageServer
from scubalspy.scubalspy_config import Language, ScubalspyConfig
from scubalspy.scubalspy_logger import ScubalspyLogger

from cdex.tools.contracts import result


LANGUAGES = {
    ".py": Language.PYTHON,
    ".js": Language.JAVASCRIPT,
    ".jsx": Language.JAVASCRIPT,
    ".ts": Language.TYPESCRIPT,
    ".tsx": Language.TYPESCRIPT,
    ".go": Language.GO,
    ".rs": Language.RUST,
    ".java": Language.JAVA,
    ".kt": Language.KOTLIN,
    ".rb": Language.RUBY,
    ".dart": Language.DART,
    ".cpp": Language.CPP,
    ".cc": Language.CPP,
    ".cxx": Language.CPP,
    ".h": Language.CPP,
    ".hpp": Language.CPP,
    ".cs": Language.CSHARP,
}


class LspPositionInput(BaseModel):
    """定义 LspPositionInput 的结构化数据契约。"""
    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(min_length=1)
    line: int | None = Field(default=None, ge=0)
    column: int | None = Field(default=None, ge=0)
    symbol_name: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_locator(self) -> "LspPositionInput":
        """实现 validate_locator 对应的内部处理逻辑。"""
        has_position = self.line is not None and self.column is not None
        has_partial_position = (self.line is None) != (self.column is None)
        if has_partial_position or (not has_position and self.symbol_name is None):
            raise ValueError("必须提供 symbol_name，或同时提供 line 和 column")
        return self


class LspReferencesInput(LspPositionInput):
    """定义 LspReferencesInput 的结构化数据契约。"""
    include_declaration: bool = False


ServerFactory = Callable[[Language, Path, int], Any]


class LspService:
    """按文件语言启动 scubalspy，并把 LSP 响应规范化为项目相对位置。"""
    def __init__(
        self,
        project_root: str | Path,
        *,
        timeout_seconds: int = 5,
        server_factory: ServerFactory | None = None,
    ) -> None:
        """固定项目根、请求超时和可替换的语言服务器工厂。"""
        self.project_root = Path(project_root).resolve()
        self.timeout_seconds = timeout_seconds
        self.server_factory = server_factory or _create_server

    def definition(self, request: LspPositionInput) -> dict[str, Any]:
        """按符号名或零基坐标查询定义，并统一位置结构。"""
        def operation(server: Any, path: str) -> dict[str, Any]:
            """把名称或坐标统一转换为 LSP definition 请求。"""
            line, column = self._request_position(server, path, request)
            return result(
                status="ok",
                detail={
                    "definitions": [
                        self._location(item)
                        for item in server.request_definition(path, line, column)
                    ]
                },
            )

        return self._run(request.file_path, operation)

    def references(self, request: LspReferencesInput) -> dict[str, Any]:
        """查询符号引用，识别声明位置并按配置决定是否保留。"""
        def operation(server: Any, path: str) -> dict[str, Any]:
            """实现 operation 对应的内部处理逻辑。"""
            line, column = self._request_position(server, path, request)
            definitions = {
                _location_key(self._location(item))
                for item in server.request_definition(path, line, column)
            }
            if request.symbol_name is not None:
                definitions.update(
                    _location_key(self._symbol(item))
                    for item in self._find_symbols(server, path, request.symbol_name)
                )
            references = []
            for item in server.request_references(path, line, column):
                location = self._location(item)
                location["is_declaration"] = _location_key(location) in definitions
                if request.include_declaration or not location["is_declaration"]:
                    references.append(location)
            return result(
                status="ok",
                detail={"references": references, "total_count": len(references)},
            )

        return self._run(request.file_path, operation)

    def call_hierarchy(self, request: LspPositionInput) -> dict[str, Any]:
        """准备调用层次目标，并查询上游调用者与下游被调用者。"""
        def operation(server: Any, path: str) -> dict[str, Any]:
            """实现 operation 对应的内部处理逻辑。"""
            line, column = self._request_position(server, path, request)
            targets = server.request_prepare_call_hierarchy(path, line, column)
            if not targets:
                return result(
                    status="ok",
                    detail={"target": None, "incoming_calls": [], "outgoing_calls": []},
                )
            target = targets[0]
            incoming = [
                self._call_relation(item, "from")
                for item in server.request_incoming_calls(target)
            ]
            outgoing = [
                self._call_relation(item, "to")
                for item in server.request_outgoing_calls(target)
            ]
            return result(
                status="ok",
                detail={
                    "target": self._call_item(target),
                    "incoming_calls": incoming,
                    "outgoing_calls": outgoing,
                },
            )

        return self._run(request.file_path, operation)

    def _run(
        self,
        file_path: str,
        operation: Callable[[Any, str], dict[str, Any]],
    ) -> dict[str, Any]:
        """校验文件、选择语言服务器，并把启动/超时异常映射为 ToolResult。"""
        try:
            path = self._resolve(file_path)
        except ValueError as error:
            return result(status="denied", reason=str(error))
        language = LANGUAGES.get(path.suffix.lower())
        if language is None:
            return result(status="unavailable", reason="no_server")
        relative = path.relative_to(self.project_root).as_posix()
        try:
            server = self.server_factory(language, self.project_root, self.timeout_seconds)
            with server.start_server() as active_server:
                return operation(active_server, relative)
        except TimeoutError as error:
            return result(
                status="timeout",
                reason="lsp_timeout",
                detail={"error": str(error)},
            )
        except Exception as error:
            return result(
                status="unavailable",
                reason="init_failed",
                detail={"error": str(error)},
            )

    def _resolve(self, value: str) -> Path:
        """只接受存在于项目根内的相对普通文件。"""
        if Path(value).is_absolute() or ":" in value:
            raise ValueError("file_path 必须是项目相对路径")
        path = (self.project_root / value).resolve()
        if self.project_root not in path.parents or not path.is_file():
            raise ValueError("file_path 不存在或超出项目目录")
        return path

    def _location(self, value: Any) -> dict[str, Any]:
        """将 Location 或 LocationLink 转换为统一文件路径与范围。"""
        return {
            "file_path": self._uri_path(_get(value, "uri", "targetUri")),
            "range": _range(_get(value, "range", "targetSelectionRange", "targetRange")),
        }

    def _symbol(self, value: Any) -> dict[str, Any]:
        """规范化文档符号的名称、类型、容器和位置。"""
        location = self._location(_get(value, "location") or value)
        return {
            **location,
            "name": _get(value, "name") or "",
            "kind": _get(value, "kind"),
            "container_name": _get(value, "containerName", "container_name"),
        }

    def _find_symbols(self, server: Any, path: str, symbol_name: str) -> list[Any]:
        """在文档符号结果中执行精确名称匹配。"""
        response = server.request_document_symbols(path)
        symbols = response[0] if isinstance(response, tuple) else response
        return [item for item in (symbols or []) if _get(item, "name") == symbol_name]

    def _request_position(
        self,
        server: Any,
        path: str,
        request: LspPositionInput,
    ) -> tuple[int, int]:
        """优先使用显式坐标，否则在符号范围内定位真实标识符列。"""
        if request.line is not None and request.column is not None:
            return request.line, request.column
        source = self.project_root / path
        symbol_name = request.symbol_name or ""
        if source.suffix.lower() == ".py":
            position = _python_symbol_position(source, symbol_name)
            if position is not None:
                return position
        symbols = self._find_symbols(server, path, symbol_name)
        if symbols:
            start = self._symbol(symbols[0])["range"]["start"]
            return start["line"], start["character"]
        raise ValueError(f"文件中找不到符号: {request.symbol_name}")

    def _call_item(self, value: Any) -> dict[str, Any]:
        """实现 call_item 对应的内部处理逻辑。"""
        return {
            "name": _get(value, "name") or "",
            "kind": _get(value, "kind"),
            "file_path": self._uri_path(_get(value, "uri")),
            "range": _range(_get(value, "range", "selectionRange")),
        }

    def _call_relation(self, value: Any, item_key: Literal["from", "to"]) -> dict[str, Any]:
        """实现 call_relation 对应的内部处理逻辑。"""
        item = _get(value, item_key, "from_" if item_key == "from" else item_key)
        ranges = [
            _range(item) for item in (_get(value, "fromRanges", "from_ranges") or [])
        ]
        return {
            "item": self._call_item(item),
            "from_ranges": _unique_ranges(ranges),
        }

    def _uri_path(self, value: Any) -> str:
        """实现 uri_path 对应的内部处理逻辑。"""
        if not isinstance(value, str):
            return ""
        parsed = urlparse(value)
        candidate = Path(unquote(parsed.path.lstrip("/"))) if parsed.scheme == "file" else Path(value)
        if parsed.scheme == "file" and len(parsed.path) >= 3 and parsed.path[2] == ":":
            candidate = Path(unquote(parsed.path.lstrip("/")))
        try:
            return candidate.resolve().relative_to(self.project_root).as_posix()
        except (OSError, ValueError):
            return candidate.as_posix()


def create_lsp_tools(
    project_root: str | Path,
    *,
    timeout_seconds: int = 5,
    server_factory: ServerFactory | None = None,
) -> list[BaseTool]:
    """创建并返回配置完成的对象。"""
    service = LspService(
        project_root,
        timeout_seconds=timeout_seconds,
        server_factory=server_factory,
    )

    @tool("lsp_definition", args_schema=LspPositionInput)
    def lsp_definition(
        file_path: str,
        line: int | None = None,
        column: int | None = None,
        symbol_name: str | None = None,
    ) -> dict[str, Any]:
        """精确查找变量、函数、类或导入符号的定义位置。

        用户询问“在哪里定义、在哪实现、定义在哪、实现在哪、跳转定义”时必须先调用
        本工具，不得先用 grep/read_file/全文搜索猜测。传入引用所在 ``file_path`` 和 ``symbol_name``，或
        从 0 开始的 ``line``/``column``。Python 导入符号会先定位真实 NAME token，
        再由 Pyright 跳到定义文件和范围。只有返回 unavailable、failed、timeout 或空结果
        时才可降级到文本检索。示例：test.py 导入 quick_sort 时，调用
        ``lsp_definition(file_path="test.py", symbol_name="quick_sort")``。
        """
        return service.definition(LspPositionInput(
            file_path=file_path, line=line, column=column, symbol_name=symbol_name
        ))

    @tool("lsp_references", args_schema=LspReferencesInput)
    def lsp_references(
        file_path: str,
        line: int | None = None,
        column: int | None = None,
        symbol_name: str | None = None,
        include_declaration: bool = False,
    ) -> dict[str, Any]:
        """精确查找符号在工作区中的全部引用。

        用户询问“在哪里使用、谁引用了、哪些地方调用、修改会影响哪里”时必须先调用
        本工具，不得先用 grep 替代符号级引用分析。支持文件加符号名或零基行列坐标；
        仅当 LSP 不可用、失败、超时或返回空结果时才可降级文本搜索。
        """
        return service.references(LspReferencesInput(
            file_path=file_path,
            line=line,
            column=column,
            symbol_name=symbol_name,
            include_declaration=include_declaration,
        ))

    @tool("lsp_call_hierarchy", args_schema=LspPositionInput)
    def lsp_call_hierarchy(
        file_path: str,
        line: int | None = None,
        column: int | None = None,
        symbol_name: str | None = None,
    ) -> dict[str, Any]:
        """查询函数或方法的上游调用者和下游被调用者。

        用户询问“谁调用它、它调用谁、调用链或调用层次是什么”时必须先调用本工具。
        只有 LSP 不可用、失败、超时或返回空结果时才可降级文本分析。
        """
        return service.call_hierarchy(
            LspPositionInput(
                file_path=file_path, line=line, column=column, symbol_name=symbol_name
            )
        )

    return [lsp_definition, lsp_references, lsp_call_hierarchy]


def _create_server(language: Language, root: Path, timeout: int) -> SyncLanguageServer:
    """创建并返回配置完成的对象。"""
    return SyncLanguageServer.create(
        ScubalspyConfig(code_language=language),
        ScubalspyLogger(),
        str(root),
        timeout=timeout,
    )


def _get(value: Any, *names: str) -> Any:
    """实现 get 对应的内部处理逻辑。"""
    for name in names:
        if isinstance(value, dict) and name in value:
            return value[name]
        if hasattr(value, name):
            return getattr(value, name)
    return None


def _range(value: Any) -> dict[str, dict[str, int]]:
    """实现 range 对应的内部处理逻辑。"""
    return {
        "start": _position(_get(value, "start")),
        "end": _position(_get(value, "end")),
    }


def _position(value: Any) -> dict[str, int]:
    """实现 position 对应的内部处理逻辑。"""
    return {
        "line": int(_get(value, "line") or 0),
        "character": int(_get(value, "character") or 0),
    }


def _location_key(value: dict[str, Any]) -> tuple[Any, ...]:
    """实现 location_key 对应的内部处理逻辑。"""
    start = value["range"]["start"]
    return value["file_path"], start["line"], start["character"]


def _unique_ranges(values: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """实现 unique_ranges 对应的内部处理逻辑。"""
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for value in values:
        key = json.dumps(value, sort_keys=True)
        if key not in seen:
            seen.add(key)
            unique.append(value)
    return unique


def _find_position(path: Path, text: str, *, occurrence: int = 1) -> tuple[int, int]:
    """实现 find_position 对应的内部处理逻辑。"""
    if occurrence < 1:
        raise ValueError("occurrence 必须大于零")
    remaining = occurrence
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        start = 0
        while True:
            column = line.find(text, start)
            if column < 0:
                break
            remaining -= 1
            if remaining == 0:
                return line_number, column
            start = column + len(text)
    raise ValueError(f"在 {path} 中找不到第 {occurrence} 个 {text!r}")


def _python_symbol_position(path: Path, symbol_name: str) -> tuple[int, int] | None:
    """定位 Python 的真实 NAME token，返回 LSP 使用的零基行列。"""
    source = path.read_text(encoding="utf-8-sig")
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.NAME and token.string == symbol_name:
                return token.start[0] - 1, token.start[1]
    except (tokenize.TokenError, IndentationError):
        return None
    return None


def main() -> int:
    """解析入口参数并执行该模块的主流程。"""
    workspace = Path.cwd().resolve()
    source = workspace / "cdex" / "tools" / "lsp.py"
    if not source.is_file():
        workspace = Path(__file__).resolve().parents[2]
        source = Path(__file__).resolve()
    relative = source.relative_to(workspace).as_posix()
    tools = {item.name: item for item in create_lsp_tools(workspace)}
    examples = {
        # 跳转定义：模拟 Agent 调用 @tool，按文件名和符号名查找 lsp_references 的定义。
        "go_to_definition": tools["lsp_definition"].invoke({
            "file_path": relative,
            "symbol_name": "lsp_references",
        }),
        # 查找引用：模拟 Agent 调用 @tool，查找 LspService.references 在工作区中的使用位置。
        "find_references": tools["lsp_references"].invoke({
            "file_path": relative,
            "symbol_name": "references",
            "include_declaration": True,
        }),
        # 调用层次：模拟 Agent 调用 @tool，查看 definition 被谁调用及其内部调用了什么。
        "call_hierarchy": tools["lsp_call_hierarchy"].invoke({
            "file_path": relative,
            "symbol_name": "definition",
        }),
    }
    print(json.dumps(examples, ensure_ascii=False, indent=2))
    return 0 if all(item["status"] == "ok" for item in examples.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
