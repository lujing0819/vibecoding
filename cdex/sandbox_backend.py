"""实现项目文件读写与 Docker 隔离执行之间的安全桥接。"""

# 启用延迟解析类型注解，避免前向引用在导入阶段失败。
from __future__ import annotations

# 导入异步工具，用线程运行同步文件与命令操作。
import asyncio
# 导入正则表达式，用于识别路径、命令和技能前置元数据。
import re
# 导入 shell 分词器，解析命令中明确出现的文件参数。
import shlex
# 导入文件操作工具，复制暂存文件并清理沙箱目录。
import shutil
# 导入路径类型，统一处理工作区和沙箱文件路径。
from pathlib import Path

# 导入 YAML 解析器，只提取技能文件的公开元数据。
import yaml

# 导入 Deep Agents 的工作区文件后端实现。
from deepagents.backends import FilesystemBackend
# 导入与内置 edit_file 相同的精确字符串替换规则。
from deepagents.backends.utils import perform_string_replacement
# 导入 Deep Agents 后端协议中的结果和能力类型。
from deepagents.backends.protocol import (
    # 文件删除操作的返回类型。
    DeleteResult,
    # 文件字符串替换操作的返回类型。
    EditResult,
    # 沙箱命令执行的返回类型。
    ExecuteResponse,
    # 单个上传文件的返回类型。
    FileUploadResponse,
    # 单个下载文件的返回类型。
    FileDownloadResponse,
    # 文件名模式检索的返回类型。
    GlobResult,
    # 文件正文搜索的返回类型。
    GrepResult,
    # 目录列表的返回类型。
    LsResult,
    # 文件读取的返回类型。
    ReadResult,
    # 隔离执行后端的协议接口。
    SandboxBackendProtocol,
    # 文件写入的返回类型。
    WriteResult,
)
# 导入 Docker 沙箱及其启动异常。
from deepagents_docker import DockerError, DockerSandbox

# 导入 Docker 不可用时的 WSL 沙箱与异常。
from cdex.wsl_sandbox import WslSandbox, WslSandboxError
# 导入工具审批请求的数据结构和审批服务接口。
from cdex.approval import ApprovalOperation, ApprovalProvider
# 导入用户数据目录下的沙箱暂存目录。
from cdex.paths import SANDBOX_ROOT
# 导入任务状态、计划和验证计划类型。
from cdex.tasks import TaskManager, TaskPlan, VerificationPlan


# 禁止把环境变量文件复制进命令沙箱。
DENIED_FILE_NAMES = frozenset({".env"})
# 禁止把常见私钥或证书文件复制进命令沙箱。
DENIED_FILE_SUFFIXES = frozenset({".key", ".pem", ".p12", ".pfx"})


# 定义只允许审核 Agent 读取工作区的文件后端。
class ReviewFilesystemBackend(FilesystemBackend):
    """Allow the review Agent to inspect workspace files without changing them."""

    # 初始化审核后端，限定项目根目录。
    def __init__(self, project_root: str | Path) -> None:
        # 将路径固定到工作区，并使用虚拟路径模式。
        super().__init__(root_dir=Path(project_root).resolve(), virtual_mode=True)

    # 声明路径转换方法不依赖实例状态。
    @staticmethod
    # 把审核请求中的容器路径映射到工作区路径。
    def _workspace_path(path: str) -> str:
        # 容器共享目录本身对应审核文件工具的工作区根目录。
        # 识别容器共享目录根路径。
        if path == "/shared":
            # 将容器根路径转换为工作区根路径。
            # 将共享目录根路径映射为工作区虚拟根路径。
            return "/"
        # 容器共享目录下的文件对应工作区中的同名相对路径。
        # 识别容器共享目录下的具体文件。
        if path.startswith("/shared/"):
            # 去掉 /shared 前缀，保留工作区根路径所需的斜杠。
            # 移除 /shared 前缀，保留文件的工作区相对位置。
            return path[len("/shared"):]
        # 其他路径已经是文件工具可使用的路径，直接返回。
        # 保持其他文件路径不变。
        return path

    # 为审核 Agent 提供只读文件内容接口。
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        # 转换文件路径后调用父类的安全读取实现。
        return super().read(self._workspace_path(file_path), offset, limit)

    # 为审核 Agent 提供只读目录列表接口。
    def ls(self, path: str) -> LsResult:
        # 转换路径后沿用父类目录列表实现。
        return super().ls(self._workspace_path(path))

    # 为审核 Agent 提供只读文件名检索接口。
    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        # 转换检索模式和可选目录后调用父类。
        return super().glob(self._workspace_path(pattern), self._workspace_path(path) if path else path)

    # 为审核 Agent 提供只读正文搜索接口。
    def grep(self, pattern: str, path: str | None = None, glob: str | None = None,
             # 声明搜索次数上限和上下文行数参数。
             *, max_count: int | None = None, context_lines: int = 0) -> GrepResult:
        # 转换搜索根路径，沿用父类的正文搜索逻辑。
        return super().grep(pattern, self._workspace_path(path) if path else path, glob,
                            # 把匹配数量和上下文行数传给父类。
                            max_count=max_count, context_lines=context_lines)

    # 拒绝审核 Agent 的同步文件写入。
    def write(self, file_path: str, content: str) -> WriteResult:
        # 返回只读限制错误，不触碰工作区。
        return WriteResult(error="审核 Agent 只能读取文件")

    # 拒绝审核 Agent 的异步文件写入。
    async def awrite(self, file_path: str, content: str) -> WriteResult:
        # 复用同步写入的拒绝结果。
        return self.write(file_path, content)

    # 拒绝审核 Agent 的同步文本替换。
    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        # 返回只读限制错误，不修改文件。
        return EditResult(error="审核 Agent 只能读取文件")

    # 拒绝审核 Agent 的异步文本替换。
    async def aedit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        # 复用同步编辑的拒绝结果。
        return self.edit(file_path, old_string, new_string, replace_all)

    # 拒绝审核 Agent 删除文件或目录。
    def delete(self, file_path: str) -> DeleteResult:
        # 返回只读限制错误。
        return DeleteResult(error="审核 Agent 只能读取文件")

    # 拒绝审核 Agent 异步删除。
    async def adelete(self, file_path: str) -> DeleteResult:
        # 复用同步删除的拒绝结果。
        return self.delete(file_path)

    # 拒绝审核 Agent 批量上传文件。
    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        # 为每个上传文件分别返回只读错误。
        return [FileUploadResponse(path=path, error="审核 Agent 只能读取文件") for path, _ in files]

    # 拒绝审核 Agent 异步批量上传。
    async def aupload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        # 复用同步上传的拒绝结果。
        return self.upload_files(files)


# 定义只暴露技能索引信息的文件后端。
class SkillIndexBackend(ReviewFilesystemBackend):
    """只向主 Agent 暴露技能元数据，不暴露正文或附件。"""

    # 阻止主 Agent 直接读取技能正文。
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        # 告知技能正文只能通过独立的 run_skill 使用。
        return ReadResult(error="技能正文只能通过 run_skill 在独立 Agent 中使用")

    # 阻止主 Agent 在技能目录内搜索正文。
    def grep(self, pattern: str, path: str | None = None, glob: str | None = None,
             # 保留搜索接口所需的分页和上下文参数。
             *, max_count: int | None = None, context_lines: int = 0) -> GrepResult:
        # 返回技能正文搜索受限的原因。
        return GrepResult(error="技能目录不支持正文搜索；请使用技能名称和描述选择 run_skill")

    # 异步搜索同样遵守技能正文访问限制。
    async def agrep(self, pattern: str, path: str | None = None, glob: str | None = None,
                    # 保留异步接口的分页和上下文参数。
                    *, max_count: int | None = None, context_lines: int = 0) -> GrepResult:
        # 复用同步搜索的拒绝逻辑。
        return self.grep(pattern, path, glob, max_count=max_count, context_lines=context_lines)

    # 处理批量下载技能文件的请求。
    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        # 先按只读文件后端读取请求的文件。
        responses = super().download_files(paths)
        # 逐项审查下载结果，防止技能附件或正文外泄。
        for response in responses:
            # 跳过已有错误或没有文件内容的结果。
            if response.error or response.content is None:
                # 继续处理下一个下载结果。
                continue
            # 只允许名为 SKILL.md 的技能说明文件。
            if Path(response.path).name != "SKILL.md":
                # 清空附件的下载内容。
                response.content = None
                # 把附件访问标记为权限拒绝。
                response.error = "permission_denied"
                # 继续检查下一个文件。
                continue
            # 匹配技能 Markdown 开头的 YAML frontmatter。
            match = re.match(rb"\A---\r?\n.*?\r?\n---\r?\n", response.content, re.DOTALL)
            # 缺少合法 frontmatter 时拒绝返回正文。
            if match is None:
                # 清空没有 frontmatter 的文件内容。
                response.content = b""
                # 继续检查下一个文件。
                continue
            # 开始解析匹配到的技能元数据。
            try:
                # 用 UTF-8 解码并解析 YAML frontmatter。
                frontmatter = yaml.safe_load(match.group(0).decode("utf-8").split("---", 2)[1])
            # 捕获无效 UTF-8 或无效 YAML。
            except (UnicodeDecodeError, yaml.YAMLError):
                # 解析失败时清空文件内容。
                response.content = b""
                # 继续检查下一个文件。
                continue
            # 要求 frontmatter 是键值映射。
            if not isinstance(frontmatter, dict):
                # 类型不符时清空下载内容。
                response.content = b""
                # 继续检查下一个文件。
                continue
            # 仅保留技能名称和简介两个公开字段。
            metadata = {key: frontmatter[key] for key in ("name", "description") if key in frontmatter}
            # 重新编码最小 frontmatter，不返回技能正文。
            response.content = f"---\n{yaml.safe_dump(metadata, allow_unicode=True)}---\n".encode("utf-8")
        # 返回审查后的逐文件下载结果。
        return responses


# 定义工作区文件直接编辑、命令在隔离环境执行的项目后端。
class ProjectBackend(FilesystemBackend, SandboxBackendProtocol):
    """直接管理项目文件，并将命令交给 Docker 或 WSL 隔离执行。"""

    # 初始化工作区路径、审批策略和命令沙箱。
    def __init__(
        # 接收当前后端实例，以保存工作区和沙箱状态。
        self,
        # 项目根路径可由字符串或 Path 提供。
        project_root: str | Path,
        # 后续参数必须按关键字传入。
        *,
        # 可注入已有 Docker 实例，便于测试或复用。
        docker: DockerSandbox | None = None,
        # 注入决定命令和删除是否允许的审批服务。
        approval_provider: ApprovalProvider | None = None,
        # 配置工作区普通写入是否自动批准。
        auto_approve_workspace_edits: bool = True,
    # 声明当前方法的返回类型为空。
    ) -> None:
        """绑定项目根与沙箱暂存目录，并按资源限制创建 Docker 容器。"""
        # 解析项目根绝对路径，作为文件访问边界。
        self.project_root = Path(project_root).resolve()
        # 保存命令沙箱的暂存目录。
        self.sandbox_root = SANDBOX_ROOT
        # 确保暂存目录存在。
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        # 保存审批提供方。
        self.approval_provider = approval_provider
        # 保存普通工作区编辑的自动审批选项。
        self.auto_approve_workspace_edits = auto_approve_workspace_edits
        # 请求开始前没有待处理任务目标。
        self._task_goal: str | None = None
        # 请求开始前没有任务会话标识。
        self._task_session_id: str | None = None
        # 只有首次文件改动时才创建 TaskManager。
        self._task_manager: TaskManager | None = None
        # 保留最近完成的任务管理器供调用方检查结果。
        self.last_task_manager: TaskManager | None = None
        # 初始化父类文件后端，使用工作区虚拟路径。
        super().__init__(root_dir=self.project_root, virtual_mode=True)
        # 检查调用方是否提供现成 Docker 沙箱。
        if docker is not None:
            # 直接使用注入的沙箱实例。
            self._docker = docker
        # 未注入时自行创建隔离执行环境。
        else:
            # 先尝试启动 Docker 沙箱。
            try:
                # 为命令建立 Docker 隔离运行环境。
                self._docker = DockerSandbox(
                    # 仅把暂存目录映射给容器。
                    shared_dir=self.sandbox_root,
                    # 默认禁止容器外网访问。
                    allow_outbound_traffic=False,
                    # 限制单条命令的默认运行时长。
                    timeout=120,
                    # 限制命令输出大小。
                    max_output_bytes=100_000,
                    # 限制容器可用内存。
                    memory="512m",
                    # 限制容器 CPU 配额。
                    cpus=1.0,
                    # 限制容器可创建的进程数。
                    pids_limit=128,
                )
            # 捕获 Docker 不可用的启动错误。
            except DockerError as docker_error:
                # 尝试用 WSL 沙箱替代 Docker。
                try:
                    # 建立 WSL 隔离执行环境。
                    self._docker = WslSandbox(
                        # 同样只共享暂存目录。
                        shared_dir=self.sandbox_root,
                        # 保持命令运行时间上限。
                        timeout=120,
                        # 保持命令输出大小上限。
                        max_output_bytes=100_000,
                    )
                # 捕获 WSL 沙箱也不可用的错误。
                except WslSandboxError as wsl_error:
                    # 合并两个隔离执行环境的失败信息。
                    raise WslSandboxError(
                        # 向调用方说明 Docker 和 WSL 的具体故障。
                        f"Docker 不可用（{docker_error}），WSL2 兜底也不可用（{wsl_error}）"
                    # 保留 WSL 原异常作为错误来源。
                    ) from wsl_error

    # 把沙箱标识暴露为只读属性。
    @property
    # 读取当前隔离执行环境的标识。
    def id(self) -> str:
        """返回底层 Docker 沙箱的唯一标识。"""
        # 返回 Docker 或 WSL 沙箱的实例 ID。
        return self._docker.id

    # 开始一轮 Agent 请求的任务上下文。
    def begin_task(self, goal: str, session_id: str) -> None:
        """为一次 Agent 请求准备任务；只读请求不创建任务文件。"""
        # 已有任务目标表示上一轮还未结束。
        if self._task_goal is not None:
            # 拒绝重叠任务，防止事务状态串轮。
            raise RuntimeError("另一个任务仍在执行")
        # 保存本轮用户目标。
        self._task_goal = goal
        # 保存本轮唯一任务会话 ID。
        self._task_session_id = session_id
        # 清空上一轮正在使用的 TaskManager。
        self._task_manager = None

    # 结束本轮任务并提交或取消其文件事务。
    def finish_task(self, *, success: bool) -> dict | None:
        """完成或回滚本轮实际修改过文件的任务。"""
        # 取出本轮是否实际创建了任务管理器。
        manager = self._task_manager
        # 清空当前任务目标，允许下一轮开始。
        self._task_goal = None
        # 清空当前任务会话标识。
        self._task_session_id = None
        # 断开当前任务管理器引用。
        self._task_manager = None
        # 未编辑文件时没有任务可提交。
        if manager is None:
            # 直接结束只读请求。
            return None
        # 保留当前任务的最终记录。
        self.last_task_manager = manager
        # 图执行未成功时取消事务。
        if not success:
            # 尝试回滚本轮的文件改动。
            return manager.cancel("agent_failed_or_cancelled")
        # 图成功后将任务转入验证阶段。
        verifying = manager.mark_verifying()
        # 无法进入验证阶段时返回状态错误。
        if verifying["status"] != "ok":
            # 把状态转换失败交给上层处理。
            return verifying
        # 当前还没有项目级测试门禁，不能把 Agent 结束等同于验证通过。
        # 提交事务，同时明确标记未做项目级验证。
        return manager.complete(verified=False)

    # 根据文件路径取得或创建当前编辑事务。
    def _task_edit_session(self, file_path: str):
        """首次写入时创建快速任务，后续写入动态加入文件计划。"""
        # 用父类路径校验解析目标工作区文件。
        # 例：project_root=C:\\work\demo、file_path="/src/app.py" 时，
        # target 会变成 C:\\work\\demo\\src\\app.py；这里只允许项目目录内的路径。
        target = self._resolve_path(file_path)
        # 转换为任务计划中的工作区相对路径。
        # 上例会得到 relative="src/app.py"，供 EditSession 和 allowed_files 统一比较。
        relative = target.relative_to(self.project_root).as_posix()
        # 读取本轮已建立的任务管理器。
        manager = self._task_manager
        # 首次写文件时尚无任务管理器。
        if manager is None:
            # 用工作区和本轮会话 ID 创建 TaskManager。
            manager = TaskManager(self.project_root, self._task_session_id)
            # 用用户目标启动快速任务。
            started = manager.start(self._task_goal, fast_path=True)
            # 检查快速任务是否成功创建。
            if started["status"] != "ok":
                # 失败时把任务错误反馈给文件工具。
                raise RuntimeError(started["reason"])
            # 构造首次改动对应的最小任务计划。
            plan = TaskPlan(
                # 以当前用户请求作为任务目标。
                goal=self._task_goal,
                # 存在的文件登记为待修改文件。
                files_to_change=[relative] if target.exists() else [],
                # 不存在的文件登记为待创建文件。
                files_to_create=[] if target.exists() else [relative],
                # 此快速路径暂不预设具体步骤。
                steps=[],
                # 此快速路径暂不预设项目验证命令。
                verification=VerificationPlan(),
            )
            # 创建关联的 EditSession 并进入执行阶段。
            begun = manager.begin_fast_path(plan)
            # 检查编辑事务是否建立成功。
            if begun["status"] != "ok":
                # 失败时中断文件修改。
                raise RuntimeError(begun["reason"])
            # 保存当前任务管理器供后续文件操作复用。
            self._task_manager = manager
        # 已有任务管理器时进入动态登记分支。
        else:
            # 把本轮新发现的文件加入任务计划。
            registered = manager.register_file(relative, creating=not target.exists())
            # 检查文件登记是否成功。
            if registered["status"] != "ok":
                # 登记失败时阻止写入。
                raise RuntimeError(registered["reason"])
        # 返回编辑事务和规范化文件路径。
        return manager.edit_session, relative

    # 处理 Agent 工具的普通文件写入。
    def write(self, file_path: str, content: str) -> WriteResult:
        """写入目标内容并维护相关状态。"""
        # 禁止把容器 /shared 路径冒充工作区路径。
        if _is_container_path(file_path):
            # 返回路径使用错误，避免意外创建 shared 目录。
            return WriteResult(error="/shared 是容器路径，文件工具不得在项目中创建 shared 目录")
        # 非自动批准模式下请求工作区编辑许可。
        if not self.auto_approve_workspace_edits and not self._approve(
            # 说明审批类别、目标路径和工具名称。
            "workspace_edit", "允许修改 workspace 文件？", file_path, "write_file",
            # 只把目标文件路径提供给审批器。
            {"file_path": file_path},
        ):
            # 审批被拒时返回错误，文件保持不变。
            return WriteResult(error="用户未批准 workspace 文件修改")
        # 没有本轮任务上下文时走父类直接写入。
        if self._task_goal is None:
            # 沿用父类工作区写入实现。
            return super().write(file_path, content)
        # 进入带事务的写入处理。
        try:
            # 取得任务编辑事务并登记目标文件。
            session, relative = self._task_edit_session(file_path)
            # 经 EditSession 保存快照、检查冲突并写入文本。
            outcome = session.write_text(relative, content)
            # 把事务结果转换成文件工具的标准返回类型。
            return WriteResult(path=file_path) if outcome["status"] == "ok" else WriteResult(error=outcome["reason"])
        # 捕获路径、文件系统或任务状态错误。
        except (OSError, RuntimeError, ValueError) as error:
            # 将错误文字返回给 Agent 文件工具。
            return WriteResult(error=str(error))

    # 提供异步文件写入接口。
    async def awrite(self, file_path: str, content: str) -> WriteResult:
        # 在线程中运行同步写入，避免阻塞事件循环。
        return await asyncio.to_thread(self.write, file_path, content)

    # 处理 Agent 工具的精确字符串替换。
    def edit(
        # 接收当前后端实例，以读取任务状态和审批策略。
        self,
        # 声明被编辑的目标文件路径。
        file_path: str,
        # 声明待匹配的旧文本。
        old_string: str,
        # 声明用于替换的新文本。
        new_string: str,
        # 控制是否替换全部匹配项。
        replace_all: bool = False,
    # 参数列表结束，声明返回文本替换结果。
    ) -> EditResult:
        """拒绝伪造的容器路径后，在项目目录内执行字符串替换。"""
        # 禁止把 /shared 容器路径当作工作区文件路径。
        if _is_container_path(file_path):
            # 向 Agent 返回容器路径使用错误。
            return EditResult(error="/shared 是容器路径，文件工具不得访问项目 shared 目录")
        # 非自动批准模式下请求文本编辑许可。
        if not self.auto_approve_workspace_edits and not self._approve(
            # 说明本次审批使用 edit_file 工具。
            "workspace_edit", "允许修改 workspace 文件？", file_path, "edit_file",
            # 向审批器提供编辑的目标文件路径。
            {"file_path": file_path},
        ):
            # 用户拒绝编辑时直接返回错误。
            return EditResult(error="用户未批准 workspace 文件修改")
        # 没有本轮任务上下文时沿用父类编辑。
        if self._task_goal is None:
            # 执行原有工作区文本替换实现。
            return super().edit(file_path, old_string, new_string, replace_all)
        # 开始带事务的精确字符串替换。
        try:
            # 解析并校验目标工作区路径。
            target = self._resolve_path(file_path)
            # 替换操作要求目标已存在且为普通文件。
            if not target.is_file():
                # 文件缺失时返回标准编辑错误。
                return EditResult(error=f"Error: File '{file_path}' not found")
            # 按 UTF-8 读取原文件内容。
            content = target.read_text(encoding="utf-8")
            # 把旧文本换行符统一为 LF。
            old_string = old_string.replace("\r\n", "\n").replace("\r", "\n")
            # 把新文本换行符统一为 LF。
            new_string = new_string.replace("\r\n", "\n").replace("\r", "\n")
            # 使用与原文件工具一致的替换规则。
            replaced = perform_string_replacement(content, old_string, new_string, replace_all)
            # 字符串结果表示替换规则返回错误。
            if isinstance(replaced, str):
                # 直接把匹配错误反馈给 Agent。
                return EditResult(error=replaced)
            # 取得替换后的正文和实际匹配次数。
            new_content, occurrences = replaced
            # 登记目标文件并获取编辑事务。
            session, relative = self._task_edit_session(file_path)
            # 由事务检查冲突并保存替换后的正文。
            outcome = session.write_text(relative, new_content)
            # 返回替换次数，或返回事务错误。
            return EditResult(path=file_path, occurrences=occurrences) if outcome["status"] == "ok" else EditResult(error=outcome["reason"])
        # 捕获读取、路径和编码异常。
        except (OSError, RuntimeError, ValueError, UnicodeError) as error:
            # 把编辑失败原因交给 Agent。
            return EditResult(error=str(error))

    # 提供异步文本编辑接口。
    async def aedit(self, file_path: str, old_string: str, new_string: str,
                    # 保留是否替换全部匹配项的参数。
                    replace_all: bool = False) -> EditResult:
        # 在线程中运行同步编辑逻辑。
        return await asyncio.to_thread(self.edit, file_path, old_string, new_string, replace_all)

    # 处理 Agent 工具的文件删除。
    def delete(self, file_path: str) -> DeleteResult:
        # 删除始终需要审批许可。
        if not self._approve(
            # 说明删除目标和工具名称。
            "delete", "允许删除 workspace 文件？", file_path, "delete_file",
            # 仅向审批服务提供目标路径。
            {"file_path": file_path},
        ):
            # 审批被拒时不删除文件。
            return DeleteResult(error="用户未批准删除文件")
        # 没有本轮任务上下文时沿用父类删除。
        if self._task_goal is None:
            # 执行原有删除逻辑，包括父类支持的目录删除。
            return super().delete(file_path)
        # 开始带事务的删除逻辑。
        try:
            # 登记待删除文件并取得编辑事务。
            session, relative = self._task_edit_session(file_path)
            # 经事务保存快照、检查冲突后删除文件。
            outcome = session.delete_file(relative)
            # 将事务结果转换为标准删除返回类型。
            return DeleteResult(path=file_path) if outcome["status"] == "ok" else DeleteResult(error=outcome["reason"])
        # 捕获文件系统或任务错误。
        except (OSError, RuntimeError, ValueError) as error:
            # 返回删除失败原因。
            return DeleteResult(error=str(error))

    # 提供异步删除接口。
    async def adelete(self, file_path: str) -> DeleteResult:
        # 在线程中运行同步删除逻辑。
        return await asyncio.to_thread(self.delete, file_path)

    # 处理批量文件上传。
    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        # 没有本轮任务上下文时沿用父类上传。
        if self._task_goal is None:
            # 执行父类的批量上传实现。
            return super().upload_files(files)
        # 准备逐文件返回结果列表。
        responses = []
        # 逐个处理待上传路径与字节内容。
        for path, content in files:
            # 捕获单个文件的错误，不中断其他文件。
            try:
                # 登记上传目标并取得编辑事务。
                session, relative = self._task_edit_session(path)
                # 经事务保存快照并写入原始字节。
                outcome = session.write_bytes(relative, content)
                # 把成功或失败结果加入本批次返回列表。
                responses.append(FileUploadResponse(path=path, error=None if outcome["status"] == "ok" else outcome["reason"]))
            # 捕获单个上传文件的错误。
            except (OSError, RuntimeError, ValueError) as error:
                # 只为当前文件记录错误。
                responses.append(FileUploadResponse(path=path, error=str(error)))
        # 返回与输入文件顺序一致的结果。
        return responses

    # 在隔离沙箱中执行命令。
    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        """执行经过校验的操作并返回结果。"""
        # 根据命令判断是否为依赖安装。
        category = "dependency_install" if re.search(
            # 匹配常见包管理器的安装或添加子命令。
            r"(?:^|\s)(?:pip|uv|poetry|npm|pnpm|yarn|cargo)\s+(?:install|add)", command, re.IGNORECASE
        # 其他命令归为普通执行类别。
        ) else "command"
        # 依审批类别设置用户看到的标题。
        title = "允许安装依赖？" if category == "dependency_install" else "允许执行命令？"
        # 请求允许执行命令或安装依赖。
        if not self._approve(category, title, command, "execute", {"command": command}):
            # 拒绝时返回 126 退出码。
            return ExecuteResponse(output="用户未批准执行命令", exit_code=126)
        # 把 /shared 文件路径转换成沙箱内可执行路径。
        normalized_command = self._normalize_container_paths(command)
        # 只暂存命令明确点名的工作区文件。
        self.stage_command_files(normalized_command)
        # 调用隔离环境运行归一化命令。
        return self._docker.execute(normalized_command, timeout=timeout)

    # 提供异步命令执行接口。
    async def aexecute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        """在线程中执行同步 Docker 命令，避免阻塞异步 Agent。"""
        # 把同步命令执行放到线程中。
        return await asyncio.to_thread(self.execute, command, timeout=timeout)

    # 准备沙箱命令需要的最小文件集。
    def stage_command_files(self, command: str) -> tuple[str, ...]:
        """Stage only existing project files explicitly named by the command."""
        # 清除上一次命令残留的暂存文件。
        self._clear_sandbox()
        # 记录本次已暂存的工作区相对路径。
        staged: list[str] = []
        # 按 shell 规则把命令拆成参数。
        tokens = shlex.split(command, posix=True)
        # 逐个检查命令参数是否指向工作区文件。
        for token in tokens:
            # 解析当前参数对应的安全文件。
            source = self._command_file(token)
            # 不是可暂存文件时跳过。
            if source is None:
                # 继续检查下一个命令参数。
                continue
            # 取得源文件相对于项目根的路径。
            # 例：源文件 C:\\work\\demo\\src\\app.py 会得到 relative=src/app.py。
            relative = source.relative_to(self.project_root)
            # 构造沙箱暂存目标路径。
            # 例：sandbox_root=C:\\Users\\me\\.cdex\\sandbox 时，目标为
            # C:\\Users\\me\\.cdex\\sandbox\\src\\app.py，而不是项目原文件。
            target = self.sandbox_root / relative
            # 确保目标父目录存在。
            target.parent.mkdir(parents=True, exist_ok=True)
            # 复制文件内容和元信息到暂存目录。
            shutil.copy2(source, target)
            # 记录暂存的相对路径。
            staged.append(relative.as_posix())
        # 补充 python -c 内直接导入的项目模块。
        for source in self._inline_python_imports(tokens):
            # 取得模块文件相对于项目根的路径。
            relative = source.relative_to(self.project_root)
            # 计算该模块在暂存目录中的位置。
            target = self.sandbox_root / relative
            # 确保模块所在目录存在。
            target.parent.mkdir(parents=True, exist_ok=True)
            # 复制直接导入的项目模块。
            shutil.copy2(source, target)
            # 记录补充暂存的模块路径。
            staged.append(relative.as_posix())
        # 保持首次出现顺序并去除重复路径。
        return tuple(dict.fromkeys(staged))

    # 关闭底层命令沙箱。
    def close(self) -> None:
        """释放当前对象持有的资源。"""
        # 释放 Docker 或 WSL 的运行资源。
        self._docker.close()

    # 封装一次工具调用的审批判定。
    def _approve(self, category: str, title: str, detail: str, tool: str,
                 # 接收审批器展示的工具参数。
                 arguments: dict[str, str]) -> bool:
        # 未提供审批器时使用后端默认放行逻辑。
        if self.approval_provider is None:
            # 返回允许执行。
            return True
        # 构造审批操作并请求用户决策。
        return self.approval_provider.request(ApprovalOperation(
            # 提供类别、标题、详情和工具参数。
            category=category, title=title, detail=detail, tool=tool, arguments=arguments,
        # 结束审批操作对象及审批请求。
        ))

    # 清空命令沙箱暂存目录。
    def _clear_sandbox(self) -> None:
        """清空上次命令的暂存文件，保证每次执行只看到本次必要内容。"""
        # 逐项检查上一条命令留下的文件或目录。
        for child in self.sandbox_root.iterdir():
            # 真实目录且不是符号链接时递归删除。
            if child.is_dir() and not child.is_symlink():
                # 删除整个暂存子目录。
                shutil.rmtree(child)
            # 普通文件或符号链接直接删除。
            else:
                # 允许文件已不存在，避免清理失败。
                child.unlink(missing_ok=True)

    # 判断命令参数是否为可安全暂存的工作区文件。
    def _command_file(self, token: str) -> Path | None:
        """把命令参数解析为安全项目文件；密钥、目录和越界路径返回 None。"""
        # 空参数或选项参数不能视为文件。
        if not token or token.startswith("-"):
            # 跳过此参数。
            return None
        # 兼容 /shared/ 开头的容器路径。
        # 例：token="/shared/src/app.py" 会先变成 relative_token="src/app.py"。
        relative_token = _shared_relative_path(token) or token
        # 解析为规范绝对路径，以便做边界检查。
        # 若项目根为 C:\\work\\demo，最终 candidate 为 C:\\work\\demo\\src\\app.py。
        candidate = (self.project_root / relative_token).resolve()
        # 阻止环境配置、私钥和证书文件进入沙箱。
        if candidate.name in DENIED_FILE_NAMES or candidate.suffix.lower() in DENIED_FILE_SUFFIXES:
            # 跳过敏感文件。
            return None
        # 避免把沙箱暂存目录自身复制进去。
        if candidate == self.sandbox_root or self.sandbox_root in candidate.parents:
            # 跳过暂存目录及其子文件。
            return None
        # 要求候选路径位于项目内且是普通文件。
        if self.project_root not in candidate.parents or not candidate.is_file():
            # 跳过越界、目录和不存在的文件。
            return None
        # 返回通过检查的工作区文件。
        return candidate

    # 把容器文件路径转换为命令沙箱中的路径。
    def _normalize_container_paths(self, command: str) -> str:
        """兼容 /shared 虚拟路径，并明确拒绝不存在的 /workspace。"""
        # 发现不存在的 /workspace 路径时拒绝。
        if re.search(r"(?<!\w)/workspace(?:/|\b)", command):
            # 提示使用 /shared 或工作区相对路径。
            raise ValueError("沙箱项目根目录是 /shared，不存在 /workspace；请使用项目相对路径")
        # 去掉 /shared 前缀，让沙箱从共享目录定位文件。
        # 例："python /shared/src/app.py" 会转换成 "python src/app.py"；
        # 沙箱的工作目录就是共享目录，因此命令仍能访问刚才暂存的文件。
        return re.sub(r"(?<!\w)/shared/(?:\./)*", "", command)

    # 寻找内联 Python 代码直接导入的项目模块。
    def _inline_python_imports(self, tokens: list[str]) -> tuple[Path, ...]:
        """从 python -c 源码提取直接导入的项目模块，补充必要暂存文件。"""
        # 没有 -c 参数时不存在内联 Python 源码。
        if "-c" not in tokens:
            # 无需补充模块文件。
            return ()
        # 定位 -c 在命令参数中的位置。
        index = tokens.index("-c")
        # -c 后缺少脚本内容时无法分析导入。
        if index + 1 >= len(tokens):
            # 返回空模块列表。
            return ()
        # 读取 -c 后面的 Python 代码字符串。
        script = tokens[index + 1]
        # 匹配普通 import 语句中的顶层模块名。
        modules = set(re.findall(r"(?:^|[;\n])\s*import\s+([A-Za-z_]\w*)", script))
        # 补充 from ... import ... 语句中的顶层模块名。
        modules.update(re.findall(r"(?:^|[;\n])\s*from\s+([A-Za-z_]\w*)\s+import\s+", script))
        # 准备需要补充暂存的模块文件列表。
        sources: list[Path] = []
        # 按模块名排序，保证暂存结果稳定。
        for module in sorted(modules):
            # 为每个模块准备候选文件路径。
            candidates = (
                # 首先检查同名顶层 Python 文件。
                self.project_root / f"{module}.py",
                # 再检查同名包的 __init__.py。
                self.project_root / module / "__init__.py",
            )
            # 选择第一个存在的模块文件并解析路径。
            source = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
            # 确保候选文件仍位于项目根之内。
            if source is not None and self.project_root in source.parents:
                # 加入本次补充暂存列表。
                sources.append(source)
        # 返回不可变的模块路径序列。
        return tuple(sources)




# 判断文件工具路径是否错误使用容器共享目录。
ProjectDockerBackend = ProjectBackend


def _is_container_path(file_path: str) -> bool:
    """判断文件工具参数是否错误地使用了容器 /shared 路径。"""
    # 把反斜杠转换为斜杠并移除开头的斜杠。
    normalized = file_path.replace("\\", "/").lstrip("/")
    # 同时识别 shared 根目录和其子路径。
    return normalized == "shared" or normalized.startswith("shared/")


# 将 /shared 文件路径转换为工作区相对路径。
def _shared_relative_path(value: str) -> str | None:
    """将 /shared 下的容器路径转换为项目相对路径。"""
    # 统一路径分隔符。
    normalized = value.replace("\\", "/")
    # 识别共享目录根路径。
    if normalized == "/shared":
        # 将共享目录根映射到当前目录。
        return "."
    # 非 /shared 子路径不需要转换。
    if not normalized.startswith("/shared/"):
        # 返回空结果，交由调用方处理原参数。
        return None
    # 移除容器共享目录前缀。
    # 例："/shared/./src/app.py" 会变成 "./src/app.py"，随后清理为 "src/app.py"。
    relative = normalized.removeprefix("/shared/")
    # 循环跳过相对路径中的 ./ 前缀。
    while relative.startswith("./"):
        # 切掉一个 ./ 前缀。
        relative = relative[2:]
    # 返回最终工作区相对路径。
    return relative
