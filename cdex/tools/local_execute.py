"""静态分析 Python 副作用，并仅在确认安全时允许宿主机本地执行。"""

from __future__ import annotations

import ast
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from cdex.tools.contracts import result


SAFE_MODULES = frozenset({
    "collections", "dataclasses", "decimal", "fractions", "functools", "heapq",
    "itertools", "json", "math", "operator", "random", "re", "statistics", "typing",
})
DANGEROUS_MODULES = frozenset({
    "ctypes", "http", "multiprocessing", "os", "pathlib", "shutil", "socket",
    "sqlite3", "subprocess", "tempfile", "urllib",
})
DANGEROUS_CALLS = frozenset({
    "open", "breakpoint", "compile", "eval", "exec", "input", "__import__",
})
DANGEROUS_METHODS = frozenset({
    "chmod", "copy", "copy2", "copyfile", "dump", "dumps", "link", "mkdir",
    "makedirs", "move", "open", "remove", "removedirs", "rename", "replace",
    "rmdir", "rmtree", "symlink", "touch", "truncate", "unlink", "write",
    "write_bytes", "write_text", "writelines",
})
SAFE_BUILTIN_CALLS = frozenset({
    "abs", "all", "any", "bool", "bytearray", "bytes", "chr", "dict", "divmod",
    "enumerate", "filter", "float", "format", "frozenset", "hash", "hex", "int",
    "isinstance", "issubclass", "iter", "len", "list", "map", "max", "min", "next",
    "oct", "ord", "pow", "print", "range", "repr", "reversed", "round", "set",
    "slice", "sorted", "str", "sum", "super", "tuple", "type", "zip",
})
SAFE_METHODS = frozenset({
    "append", "casefold", "clear", "copy", "count", "endswith", "extend", "find",
    "format", "get", "index", "insert", "items", "join", "keys", "lower", "lstrip",
    "pop", "remove", "replace", "reverse", "rsplit", "rstrip", "setdefault", "sort",
    "split", "startswith", "strip", "upper", "values",
})


class LocalExecuteInput(BaseModel):
    """定义 LocalExecuteInput 的结构化数据契约。"""
    model_config = ConfigDict(extra="forbid")

    command: str = Field(min_length=1, description="只支持 python file.py 或 python -c 'code'")
    timeout: int = Field(default=120, ge=1, le=600)


class LocalPythonSafetyAnalyzer(ast.NodeVisitor):
    """遍历 Python AST，收集所有可能修改宿主机状态或无法确认安全的行为。"""
    def __init__(self) -> None:
        """初始化拒绝原因、当前文件定义和导入模块集合。"""
        self.reasons: list[str] = []
        self.local_functions: set[str] = set()
        self.imported_modules: set[str] = set()

    def analyze(self, source: str) -> list[str]:
        """解析源码并返回去重后的风险原因；空列表表示可本地执行。"""
        try:
            tree = ast.parse(source)
        except SyntaxError as error:
            return [f"无法解析 Python: {error}"]
        self.local_functions = {
            node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }
        self.visit(tree)
        return list(dict.fromkeys(self.reasons))

    def visit_Import(self, node: ast.Import) -> None:
        """拒绝危险模块及不在标准库白名单内的普通 import。"""
        for alias in node.names:
            module = alias.name.split(".", 1)[0]
            self.imported_modules.add(module)
            if module in DANGEROUS_MODULES:
                self.reasons.append(f"导入可能产生本地副作用的模块 {module}")
            elif module not in SAFE_MODULES:
                self.reasons.append(f"无法确认模块 {module} 导入时无副作用")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """检查 from-import 的顶层模块是否可确认无副作用。"""
        module = (node.module or "").split(".", 1)[0]
        if module:
            self.imported_modules.add(module)
            if module in DANGEROUS_MODULES:
                self.reasons.append(f"导入可能产生本地副作用的模块 {module}")
            elif module not in SAFE_MODULES:
                self.reasons.append(f"无法确认模块 {module} 导入时无副作用")
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        """识别对 os.environ 等进程环境映射的直接赋值。"""
        if any(_is_environment_target(target) for target in node.targets):
            self.reasons.append("修改环境变量或进程配置")
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        """识别对环境映射执行的增量赋值。"""
        if _is_environment_target(node.target):
            self.reasons.append("修改环境变量或进程配置")
        self.generic_visit(node)

    def visit_Delete(self, node: ast.Delete) -> None:
        """把 del 语句视为潜在状态修改并要求转入沙箱。"""
        self.reasons.append("包含删除操作")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        """按危险名单、白名单和来源模块判断每个函数或方法调用。"""
        name = _call_name(node.func)
        leaf = name.rsplit(".", 1)[-1]
        if leaf in DANGEROUS_CALLS or leaf in DANGEROUS_METHODS:
            self.reasons.append(f"调用可能修改本地内容的函数 {name}")
        elif isinstance(node.func, ast.Name):
            if name not in self.local_functions and name not in SAFE_BUILTIN_CALLS:
                self.reasons.append(f"无法确认函数 {name} 无副作用")
        elif isinstance(node.func, ast.Attribute):
            root = name.split(".", 1)[0]
            if root in DANGEROUS_MODULES:
                self.reasons.append(f"调用可能产生本地副作用的 API {name}")
            elif root in self.imported_modules and root not in SAFE_MODULES:
                self.reasons.append(f"无法确认模块调用 {name} 无副作用")
            elif leaf not in SAFE_METHODS and root not in SAFE_MODULES:
                self.reasons.append(f"无法确认方法 {name} 无副作用")
        self.generic_visit(node)


class LocalExecutor:
    """在工作区边界内分析并执行无副作用的 Python 命令。"""
    def __init__(self, project_root: str | Path) -> None:
        """解析并固定工作区根目录，供后续路径边界校验。"""
        self.project_root = Path(project_root).resolve()

    def execute(self, command: str, timeout: int = 120) -> dict[str, Any]:
        """执行经过校验的操作并返回结果。"""
        try:
            arguments, sources = self._prepare(command)
        except ValueError as error:
            return result(
                status="denied",
                reason="sandbox_required",
                detail={
                    "reason": str(error),
                    "next_tool": "code_tool",
                    "command": command,
                    "required_files": [],
                    "instruction": _sandbox_instruction(),
                },
            )
        reasons: list[str] = []
        for label, source in sources:
            reasons.extend(f"{label}: {reason}" for reason in LocalPythonSafetyAnalyzer().analyze(source))
        if reasons:
            return result(
                status="denied",
                reason="sandbox_required",
                detail={
                    "reasons": reasons,
                    "next_tool": "code_tool",
                    "command": command,
                    "required_files": [label for label, _ in sources if label != "-c"],
                    "instruction": _sandbox_instruction(),
                },
            )
        environment = os.environ.copy()
        environment["PYTHONIOENCODING"] = "utf-8"
        environment["PYTHONUTF8"] = "1"
        try:
            completed = subprocess.run(
                arguments,
                cwd=self.project_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                env=environment,
            )
        except subprocess.TimeoutExpired:
            return result(status="timeout", reason="local_execution_timeout")
        output = completed.stdout
        if completed.stderr:
            output = f"{output}\n{completed.stderr}" if output else completed.stderr
        return result(
            status="ok" if completed.returncode == 0 else "failed",
            reason="" if completed.returncode == 0 else "local_execution_failed",
            detail={"exit_code": completed.returncode, "output": output.rstrip()},
        )

    def _prepare(self, command: str) -> tuple[list[str], list[tuple[str, str]]]:
        """拒绝 shell 组合命令，并解析出实际 Python 参数和待分析源码。"""
        if any(marker in command for marker in ("&&", "||", ";", "|", ">", "<", "`", "$(")):
            raise ValueError("不允许 shell 连接、重定向或命令替换")
        tokens = shlex.split(command, posix=True)
        if not tokens or Path(tokens[0]).name.lower() not in {"python", "python.exe", "python3"}:
            raise ValueError("local_execute 只允许 Python 命令")
        if len(tokens) >= 3 and tokens[1] == "-c":
            return [sys.executable, "-c", tokens[2], *tokens[3:]], [("-c", tokens[2])]
        if len(tokens) < 2 or tokens[1].startswith("-"):
            raise ValueError("只支持 python file.py 或 python -c")
        target = (self.project_root / tokens[1]).resolve()
        if self.project_root not in target.parents or not target.is_file() or target.suffix.lower() != ".py":
            raise ValueError("脚本不存在、越界或不是 Python 文件")
        sources = [(target.relative_to(self.project_root).as_posix(), target.read_text(encoding="utf-8"))]
        sources.extend(self._local_import_sources(target, sources[0][1]))
        return [sys.executable, str(target), *tokens[2:]], sources

    def _local_import_sources(self, source_path: Path, source: str) -> list[tuple[str, str]]:
        """发现同目录项目模块，使静态分析能覆盖直接本地依赖。"""
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []
        modules = {
            alias.name.split(".", 1)[0]
            for node in ast.walk(tree) if isinstance(node, ast.Import)
            for alias in node.names
        }
        modules.update(
            (node.module or "").split(".", 1)[0]
            for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
        )
        found = []
        for module in sorted(modules):
            candidate = (source_path.parent / f"{module}.py").resolve()
            if candidate.is_file() and self.project_root in candidate.parents:
                found.append((candidate.relative_to(self.project_root).as_posix(), candidate.read_text(encoding="utf-8")))
        return found


def create_local_execute_tool(project_root: str | Path) -> BaseTool:
    """创建绑定指定工作区的只读分析与本地 Python 执行工具。"""
    executor = LocalExecutor(project_root)

    @tool("local_execute", args_schema=LocalExecuteInput)
    def local_execute(command: str, timeout: int = 120) -> dict[str, Any]:
        """在宿主机安全运行已有的纯计算 Python 代码。

        对于运行 workspace 中已有 Python 代码的请求，只要从命令文本本身没有直接看出
        写文件、删改文件、修改配置或环境、数据库、网络、子进程等副作用，就应优先调用
        本工具，不要由模型提前进行复杂源码推断。仅当命令本身已经明确包含危险操作时，
        才直接改用 ``code_tool``。

        本工具只接受 ``python <项目相对路径.py>`` 或 ``python -c``。收到命令后会读取
        目标源码并做更深层的 AST 安全检查，检查导入、函数调用、文件操作、环境变量、
        数据库、网络和子进程等行为。只有确认无本地副作用时才在宿主机执行。因此主
        Agent只负责基于命令表面做初步路由，最终安全结论以本工具检查结果为准。

        本工具不创建或修改代码；用户要求创建、修改、修复代码时仍应调用
        ``code_tool``。明确包含重定向、删除、写配置或其他副作用的运行命令也应直接调用
        ``code_tool``，由 Docker 沙箱执行。

        返回 ``status=ok`` 表示本地执行完成；``failed`` 表示进程退出码非零；
        ``timeout`` 表示执行超时。返回 ``status=denied`` 且
        ``reason=sandbox_required`` 时，不得重试或改写命令绕过检查。必须读取
        ``detail.command`` 和 ``detail.required_files``，确认所需文件已经存在于 workspace
        后调用 ``code_tool(command=detail.command)``，由其使用 Docker 沙箱执行。
        """
        return executor.execute(command, timeout)

    return local_execute


def _call_name(node: ast.expr) -> str:
    """把 Name/Attribute AST 节点还原为点分调用名称。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return "<dynamic>"


def _is_environment_target(node: ast.expr) -> bool:
    """判断赋值目标是否为 os.environ 或同名环境变量映射。"""
    return isinstance(node, ast.Subscript) and _call_name(node.value) in {"os.environ", "environ"}


def _sandbox_instruction() -> str:
    """说明如何把被拒绝的本地执行请求转交给纯 code_tool。"""
    return (
        "确认 required_files 已存在于 workspace，然后调用 "
        "code_tool(command=command) 在 Docker 沙箱执行。"
        "禁止再次调用 local_execute 或修改命令绕过检查。"
    )
