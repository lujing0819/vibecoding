"""实现项目文件读写与 Docker 隔离执行之间的安全桥接。"""

from __future__ import annotations

import asyncio
import re
import shlex
import shutil
from pathlib import Path

import yaml

from deepagents.backends import FilesystemBackend
from deepagents.backends.protocol import (
    DeleteResult,
    EditResult,
    ExecuteResponse,
    FileUploadResponse,
    FileDownloadResponse,
    GlobResult,
    GrepResult,
    LsResult,
    ReadResult,
    SandboxBackendProtocol,
    WriteResult,
)
from deepagents_docker import DockerError, DockerSandbox

from cdex.wsl_sandbox import WslSandbox, WslSandboxError
from cdex.approval import ApprovalOperation, ApprovalProvider
from cdex.paths import SANDBOX_ROOT


DENIED_FILE_NAMES = frozenset({".env"})
DENIED_FILE_SUFFIXES = frozenset({".key", ".pem", ".p12", ".pfx"})


class ReviewFilesystemBackend(FilesystemBackend):
    """Allow the review Agent to inspect workspace files without changing them."""

    def __init__(self, project_root: str | Path) -> None:
        super().__init__(root_dir=Path(project_root).resolve(), virtual_mode=True)

    @staticmethod
    def _workspace_path(path: str) -> str:
        # 容器共享目录本身对应审核文件工具的工作区根目录。
        if path == "/shared":
            # 将容器根路径转换为工作区根路径。
            return "/"
        # 容器共享目录下的文件对应工作区中的同名相对路径。
        if path.startswith("/shared/"):
            # 去掉 /shared 前缀，保留工作区根路径所需的斜杠。
            return path[len("/shared"):]
        # 其他路径已经是文件工具可使用的路径，直接返回。
        return path

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        return super().read(self._workspace_path(file_path), offset, limit)

    def ls(self, path: str) -> LsResult:
        return super().ls(self._workspace_path(path))

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        return super().glob(self._workspace_path(pattern), self._workspace_path(path) if path else path)

    def grep(self, pattern: str, path: str | None = None, glob: str | None = None,
             *, max_count: int | None = None, context_lines: int = 0) -> GrepResult:
        return super().grep(pattern, self._workspace_path(path) if path else path, glob,
                            max_count=max_count, context_lines=context_lines)

    def write(self, file_path: str, content: str) -> WriteResult:
        return WriteResult(error="审核 Agent 只能读取文件")

    async def awrite(self, file_path: str, content: str) -> WriteResult:
        return self.write(file_path, content)

    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        return EditResult(error="审核 Agent 只能读取文件")

    async def aedit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        return self.edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        return DeleteResult(error="审核 Agent 只能读取文件")

    async def adelete(self, file_path: str) -> DeleteResult:
        return self.delete(file_path)

    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        return [FileUploadResponse(path=path, error="审核 Agent 只能读取文件") for path, _ in files]

    async def aupload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        return self.upload_files(files)


class SkillIndexBackend(ReviewFilesystemBackend):
    """只向主 Agent 暴露技能元数据，不暴露正文或附件。"""

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        return ReadResult(error="技能正文只能通过 run_skill 在独立 Agent 中使用")

    def grep(self, pattern: str, path: str | None = None, glob: str | None = None,
             *, max_count: int | None = None, context_lines: int = 0) -> GrepResult:
        return GrepResult(error="技能目录不支持正文搜索；请使用技能名称和描述选择 run_skill")

    async def agrep(self, pattern: str, path: str | None = None, glob: str | None = None,
                    *, max_count: int | None = None, context_lines: int = 0) -> GrepResult:
        return self.grep(pattern, path, glob, max_count=max_count, context_lines=context_lines)

    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        responses = super().download_files(paths)
        for response in responses:
            if response.error or response.content is None:
                continue
            if Path(response.path).name != "SKILL.md":
                response.content = None
                response.error = "permission_denied"
                continue
            match = re.match(rb"\A---\r?\n.*?\r?\n---\r?\n", response.content, re.DOTALL)
            if match is None:
                response.content = b""
                continue
            try:
                frontmatter = yaml.safe_load(match.group(0).decode("utf-8").split("---", 2)[1])
            except (UnicodeDecodeError, yaml.YAMLError):
                response.content = b""
                continue
            if not isinstance(frontmatter, dict):
                response.content = b""
                continue
            metadata = {key: frontmatter[key] for key in ("name", "description") if key in frontmatter}
            response.content = f"---\n{yaml.safe_dump(metadata, allow_unicode=True)}---\n".encode("utf-8")
        return responses


class ProjectDockerBackend(FilesystemBackend, SandboxBackendProtocol):
    """Edit the project directly, but execute only explicitly named files in Docker."""

    def __init__(
        self,
        project_root: str | Path,
        *,
        docker: DockerSandbox | None = None,
        approval_provider: ApprovalProvider | None = None,
        auto_approve_workspace_edits: bool = True,
    ) -> None:
        """绑定项目根与沙箱暂存目录，并按资源限制创建 Docker 容器。"""
        self.project_root = Path(project_root).resolve()
        self.sandbox_root = SANDBOX_ROOT
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        self.approval_provider = approval_provider
        self.auto_approve_workspace_edits = auto_approve_workspace_edits
        super().__init__(root_dir=self.project_root, virtual_mode=True)
        if docker is not None:
            self._docker = docker
        else:
            try:
                self._docker = DockerSandbox(
                    shared_dir=self.sandbox_root,
                    allow_outbound_traffic=False,
                    timeout=120,
                    max_output_bytes=100_000,
                    memory="512m",
                    cpus=1.0,
                    pids_limit=128,
                )
            except DockerError as docker_error:
                try:
                    self._docker = WslSandbox(
                        shared_dir=self.sandbox_root,
                        timeout=120,
                        max_output_bytes=100_000,
                    )
                except WslSandboxError as wsl_error:
                    raise WslSandboxError(
                        f"Docker 不可用（{docker_error}），WSL2 兜底也不可用（{wsl_error}）"
                    ) from wsl_error

    @property
    def id(self) -> str:
        """返回底层 Docker 沙箱的唯一标识。"""
        return self._docker.id

    def write(self, file_path: str, content: str) -> WriteResult:
        """写入目标内容并维护相关状态。"""
        if _is_container_path(file_path):
            return WriteResult(error="/shared 是容器路径，文件工具不得在项目中创建 shared 目录")
        if not self.auto_approve_workspace_edits and not self._approve(
            "workspace_edit", "允许修改 workspace 文件？", file_path, "write_file",
            {"file_path": file_path},
        ):
            return WriteResult(error="用户未批准 workspace 文件修改")
        return super().write(file_path, content)

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        """拒绝伪造的容器路径后，在项目目录内执行字符串替换。"""
        if _is_container_path(file_path):
            return EditResult(error="/shared 是容器路径，文件工具不得访问项目 shared 目录")
        if not self.auto_approve_workspace_edits and not self._approve(
            "workspace_edit", "允许修改 workspace 文件？", file_path, "edit_file",
            {"file_path": file_path},
        ):
            return EditResult(error="用户未批准 workspace 文件修改")
        return super().edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        if not self._approve(
            "delete", "允许删除 workspace 文件？", file_path, "delete_file",
            {"file_path": file_path},
        ):
            return DeleteResult(error="用户未批准删除文件")
        return super().delete(file_path)

    async def adelete(self, file_path: str) -> DeleteResult:
        return await asyncio.to_thread(self.delete, file_path)

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        """执行经过校验的操作并返回结果。"""
        category = "dependency_install" if re.search(
            r"(?:^|\s)(?:pip|uv|poetry|npm|pnpm|yarn|cargo)\s+(?:install|add)", command, re.IGNORECASE
        ) else "command"
        title = "允许安装依赖？" if category == "dependency_install" else "允许执行命令？"
        if not self._approve(category, title, command, "execute", {"command": command}):
            return ExecuteResponse(output="用户未批准执行命令", exit_code=126)
        normalized_command = self._normalize_container_paths(command)
        self.stage_command_files(normalized_command)
        return self._docker.execute(normalized_command, timeout=timeout)

    async def aexecute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        """在线程中执行同步 Docker 命令，避免阻塞异步 Agent。"""
        return await asyncio.to_thread(self.execute, command, timeout=timeout)

    def stage_command_files(self, command: str) -> tuple[str, ...]:
        """Stage only existing project files explicitly named by the command."""
        self._clear_sandbox()
        staged: list[str] = []
        tokens = shlex.split(command, posix=True)
        for token in tokens:
            source = self._command_file(token)
            if source is None:
                continue
            relative = source.relative_to(self.project_root)
            target = self.sandbox_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            staged.append(relative.as_posix())
        for source in self._inline_python_imports(tokens):
            relative = source.relative_to(self.project_root)
            target = self.sandbox_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            staged.append(relative.as_posix())
        return tuple(dict.fromkeys(staged))

    def close(self) -> None:
        """释放当前对象持有的资源。"""
        self._docker.close()

    def _approve(self, category: str, title: str, detail: str, tool: str,
                 arguments: dict[str, str]) -> bool:
        if self.approval_provider is None:
            return True
        return self.approval_provider.request(ApprovalOperation(
            category=category, title=title, detail=detail, tool=tool, arguments=arguments,
        ))

    def _clear_sandbox(self) -> None:
        """清空上次命令的暂存文件，保证每次执行只看到本次必要内容。"""
        for child in self.sandbox_root.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink(missing_ok=True)

    def _command_file(self, token: str) -> Path | None:
        """把命令参数解析为安全项目文件；密钥、目录和越界路径返回 None。"""
        if not token or token.startswith("-"):
            return None
        relative_token = _shared_relative_path(token) or token
        candidate = (self.project_root / relative_token).resolve()
        if candidate.name in DENIED_FILE_NAMES or candidate.suffix.lower() in DENIED_FILE_SUFFIXES:
            return None
        if candidate == self.sandbox_root or self.sandbox_root in candidate.parents:
            return None
        if self.project_root not in candidate.parents or not candidate.is_file():
            return None
        return candidate

    def _normalize_container_paths(self, command: str) -> str:
        """兼容 /shared 虚拟路径，并明确拒绝不存在的 /workspace。"""
        if re.search(r"(?<!\w)/workspace(?:/|\b)", command):
            raise ValueError("沙箱项目根目录是 /shared，不存在 /workspace；请使用项目相对路径")
        return re.sub(r"(?<!\w)/shared/(?:\./)*", "", command)

    def _inline_python_imports(self, tokens: list[str]) -> tuple[Path, ...]:
        """从 python -c 源码提取直接导入的项目模块，补充必要暂存文件。"""
        if "-c" not in tokens:
            return ()
        index = tokens.index("-c")
        if index + 1 >= len(tokens):
            return ()
        script = tokens[index + 1]
        modules = set(re.findall(r"(?:^|[;\n])\s*import\s+([A-Za-z_]\w*)", script))
        modules.update(re.findall(r"(?:^|[;\n])\s*from\s+([A-Za-z_]\w*)\s+import\s+", script))
        sources: list[Path] = []
        for module in sorted(modules):
            candidates = (
                self.project_root / f"{module}.py",
                self.project_root / module / "__init__.py",
            )
            source = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
            if source is not None and self.project_root in source.parents:
                sources.append(source)
        return tuple(sources)


def _is_container_path(file_path: str) -> bool:
    """判断文件工具参数是否错误地使用了容器 /shared 路径。"""
    normalized = file_path.replace("\\", "/").lstrip("/")
    return normalized == "shared" or normalized.startswith("shared/")


def _shared_relative_path(value: str) -> str | None:
    """将 /shared 下的容器路径转换为项目相对路径。"""
    normalized = value.replace("\\", "/")
    if normalized == "/shared":
        return "."
    if not normalized.startswith("/shared/"):
        return None
    relative = normalized.removeprefix("/shared/")
    while relative.startswith("./"):
        relative = relative[2:]
    return relative
