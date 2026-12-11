"""管理文件编辑快照、冲突检测、撤销、提交和回滚。"""

from __future__ import annotations

# 导入哈希库，用于检测文件内容是否发生变化。
import hashlib
# 导入 JSON 库，用于保存会话清单。
import json
# 导入文件复制工具，用于回滚文件。
import shutil
# 导入数据类相关工具，用于定义快照记录并转为字典。
from dataclasses import asdict, dataclass
# 导入路径对象，统一处理文件路径。
from pathlib import Path
# 导入 UUID 生成器，用于生成默认会话编号。
from uuid import uuid4

# 导入统一的操作结果构造函数。
from cdex.tools.contracts import result

# 导入 UTC 时间生成函数。
from .models import utc_now


@dataclass(slots=True)
class SnapshotEntry:
    """封装 SnapshotEntry 相关状态与操作。"""
    # 保存项目内的相对文件路径。
    path: str
    # 标记文件是否由本次会话新建。
    created: bool
    # 保存原始文件快照的相对路径。
    snapshot_path: str
    # 保存文件初始内容的哈希值。
    original_hash: str = ""
    # 保存会话预期的当前内容哈希值。
    expected_hash: str = ""
    # 保存文件初始修改时间，单位为纳秒。
    original_mtime_ns: int | None = None


class EditSession:
    """封装 EditSession 相关状态与操作。"""
    def __init__(
        self,
        project_root: str | Path,
        task_dir: str | Path,
        task_id: str,
        files_to_change: list[str],
        *,
        session_id: str | None = None,
        undo_stack_size: int = 50,
    ) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        # 解析并保存项目根目录。
        self.project_root = Path(project_root).resolve()
        # 解析并保存任务工作目录。
        self.task_dir = Path(task_dir).resolve()
        # 保存任务编号。
        self.task_id = task_id
        # 使用传入编号，未传入时生成唯一编号。
        self.session_id = session_id or f"edit_{uuid4().hex}"
        # 将允许修改的文件统一转换为项目相对路径。
        # 例：project_root=C:\\work\\demo、files_to_change=["/src/app.py"] 时，
        # allowed_files 会保存为 {"src/app.py"}。
        self.allowed_files = {self._relative(path) for path in files_to_change}
        # 保存撤销栈的最大长度。
        self.undo_stack_size = undo_stack_size
        # 初始化文件快照记录表。
        self.entries: dict[str, SnapshotEntry] = {}
        # 初始化撤销栈，元素依次保存路径、旧内容和新内容。
        self.undo_stack: list[tuple[str, bytes | None, bytes | None]] = []
        # 初始化外部命令记录列表。
        self.external_commands: list[str] = []
        # 将会话状态设置为打开。
        self.status = "open"
        # 设置快照文件的存放目录。
        self.snapshot_root = self.task_dir / "snapshot"
        # 创建快照目录及其父目录。
        self.snapshot_root.mkdir(parents=True, exist_ok=True)
        # 写入初始会话清单。
        self._save_manifest()

    def write_bytes(self, path: str, content: bytes) -> dict:
        """写入目标内容并维护相关状态。"""
        # 只有打开状态的会话允许写入。
        if self.status != "open":
            return result("failed", reason="session_not_open")
        # 将输入路径转换为安全的项目相对路径。
        try:
            relative = self._relative(path)
        # 路径超出项目目录时拒绝操作。
        except ValueError as error:
            return result("denied", reason="path_outside_project", detail={"error": str(error)})
        # 只允许修改任务计划中列出的文件。
        if relative not in self.allowed_files:
            return result("denied", reason="file_not_in_plan", detail={"path": relative})
        # 拼接出目标文件的绝对路径。
        target = self.project_root / relative
        # 首次操作文件时创建并保存原始快照。
        entry = self._snapshot(relative, target)
        # 读取当前文件内容，不存在时使用空值表示。
        current = target.read_bytes() if target.exists() else None
        # 计算当前内容哈希，用于并发修改检测。
        current_hash = _hash(current) if current is not None else ""
        # 当前内容与会话预期不一致时报告冲突。
        if current_hash != entry.expected_hash:
            return result(
                "failed",
                reason="file_conflict",
                retryable=True,
                detail={"path": relative},
            )
        # 确保目标文件的父目录存在。
        target.parent.mkdir(parents=True, exist_ok=True)
        # 将字节内容写入目标文件。
        target.write_bytes(content)
        # 记录本次修改，以便之后撤销。
        self.undo_stack.append((relative, current, content))
        # 只保留配置数量以内的最近撤销记录。
        self.undo_stack = self.undo_stack[-self.undo_stack_size :]
        # 更新文件的预期内容哈希。
        entry.expected_hash = _hash(content)
        # 持久化最新会话状态。
        self._save_manifest()
        # 返回成功结果和会话编号。
        return result("ok", detail={"path": relative, "session_id": self.session_id})

    def write_text(self, path: str, content: str, *, encoding: str = "utf-8") -> dict:
        """写入目标内容并维护相关状态。"""
        # 按指定编码转为字节后复用字节写入逻辑。
        return self.write_bytes(path, content.encode(encoding))

    def delete_file(self, path: str) -> dict:
        """记录原文件后删除；目录删除需要单独的事务设计。"""
        # 只有打开状态的会话允许删除文件。
        if self.status != "open":
            return result("failed", reason="session_not_open")
        # 将输入路径转换为项目相对路径。
        try:
            relative = self._relative(path)
        # 路径越界时拒绝删除。
        except ValueError as error:
            return result("denied", reason="path_outside_project", detail={"error": str(error)})
        # 只允许删除计划中声明的文件。
        if relative not in self.allowed_files:
            return result("denied", reason="file_not_in_plan", detail={"path": relative})
        # 计算目标文件路径。
        target = self.project_root / relative
        # 目录或不存在的路径不能通过文件删除接口处理。
        if not target.is_file():
            return result("failed", reason="file_not_found_or_directory", detail={"path": relative})
        # 保存删除前的文件快照。
        entry = self._snapshot(relative, target)
        # 读取删除前的内容。
        current = target.read_bytes()
        # 文件被外部修改时拒绝删除。
        if _hash(current) != entry.expected_hash:
            return result("failed", reason="file_conflict", retryable=True, detail={"path": relative})
        # 删除目标文件。
        target.unlink()
        # 记录删除操作，旧内容用于撤销。
        self.undo_stack.append((relative, current, None))
        # 限制撤销栈长度。
        self.undo_stack = self.undo_stack[-self.undo_stack_size :]
        # 空哈希表示文件当前已不存在。
        entry.expected_hash = ""
        # 保存删除后的会话状态。
        self._save_manifest()
        # 返回删除成功结果。
        return result("ok", detail={"path": relative, "session_id": self.session_id})

    def record_external_command(self, command: str) -> None:
        """实现 record_external_command 对应的内部处理逻辑。"""
        # 将外部命令追加到审计记录中。
        self.external_commands.append(command)
        # 保存新增的审计信息。
        self._save_manifest()

    def undo(self) -> dict:
        """实现 undo 对应的内部处理逻辑。"""
        # 没有历史操作时无法撤销。
        if not self.undo_stack:
            return result("failed", reason="undo_stack_empty")
        # 取出最近一次操作及其前后内容。
        relative, before, after = self.undo_stack[-1]
        # 定位需要恢复的文件。
        target = self.project_root / relative
        # 读取文件当前内容。
        current = target.read_bytes() if target.exists() else None
        # 文件已被外部修改时拒绝覆盖。
        if current != after:
            return result("failed", reason="file_conflict", retryable=True, detail={"path": relative})
        # 移除即将撤销的历史记录。
        self.undo_stack.pop()
        # 旧内容为空时删除新建文件。
        if before is None:
            target.unlink(missing_ok=True)
        else:
            # 确保原文件父目录存在。
            target.parent.mkdir(parents=True, exist_ok=True)
            # 写回撤销前的文件内容。
            target.write_bytes(before)
        # 更新会话记录中的预期哈希。
        self.entries[relative].expected_hash = _hash(before) if before is not None else ""
        # 保存撤销后的状态。
        self._save_manifest()
        # 返回撤销成功结果。
        return result("ok", detail={"path": relative, "session_id": self.session_id})

    def commit(self) -> dict:
        """实现 commit 对应的内部处理逻辑。"""
        # 只有打开状态的会话可以提交。
        if self.status != "open":
            return result("failed", reason="session_not_open")
        # 将会话状态标记为已提交。
        self.status = "committed"
        # 保存提交后的清单。
        self._save_manifest()
        # 返回提交结果及影响文件统计。
        return result(
            "ok",
            detail={
                "session_id": self.session_id,
                "action": "commit",
                "affected_files": list(self.entries),
                "restored_count": 0,
                "deleted_count": 0,
            },
        )

    def rollback(self, reason: str = "") -> dict:
        """实现 rollback 对应的内部处理逻辑。"""
        # 初始化恢复文件数量。
        restored = 0
        # 初始化删除新建文件数量。
        deleted = 0
        # 初始化回滚失败记录。
        failures: list[dict[str, str]] = []
        # 逐个处理会话中的文件。
        for relative, entry in self.entries.items():
            # 计算当前文件绝对路径。
            target = self.project_root / relative
            try:
                # 读取文件当前内容。
                current = target.read_bytes() if target.exists() else None
                # 文件发生外部变化时跳过并记录冲突。
                if (_hash(current) if current is not None else "") != entry.expected_hash:
                    failures.append({"path": relative, "error": "file_conflict"})
                    continue
                # 删除本次会话新建的文件。
                if entry.created:
                    target.unlink(missing_ok=True)
                    deleted += 1
                else:
                    # 计算原始快照文件路径。
                    snapshot = self.task_dir / entry.snapshot_path
                    # 缺少快照时无法恢复。
                    if not snapshot.exists():
                        raise FileNotFoundError(str(snapshot))
                    # 确保目标文件的父目录存在。
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # 将快照复制回目标文件。
                    shutil.copyfile(snapshot, target)
                    restored += 1
            # 捕获文件系统错误并记录失败原因。
            except OSError as error:
                failures.append({"path": relative, "error": str(error)})
        # 将会话状态标记为已回滚。
        self.status = "rolled_back"
        # 回滚后清空撤销栈。
        self.undo_stack.clear()
        # 保存回滚原因和最终状态。
        self._save_manifest(reason=reason)
        # 组装回滚结果详情。
        detail = {
            "session_id": self.session_id,
            "action": "rollback",
            "affected_files": list(self.entries),
            "restored_count": restored,
            "deleted_count": deleted,
            "partial_rollback": bool(failures),
            "failures": failures,
            "external_side_effects": bool(self.external_commands),
            "external_commands": list(self.external_commands),
        }
        # 有失败项时返回部分回滚状态，否则返回成功。
        return result("failed" if failures else "ok", reason="partial_rollback" if failures else "", detail=detail)

    def _snapshot(self, relative: str, target: Path) -> SnapshotEntry:
        """实现 snapshot 对应的内部处理逻辑。"""
        # 已有快照时直接复用，避免重复读取和覆盖。
        if relative in self.entries:
            return self.entries[relative]
        # 判断目标文件是否为本次会话新建。
        created = not target.exists()
        # 读取原文件内容，新文件使用空值。
        content = None if created else target.read_bytes()
        # 计算快照在任务目录中的相对位置。
        snapshot_relative = Path("snapshot") / relative
        # 原文件存在时写入快照。
        if content is not None:
            # 计算快照的绝对路径。
            snapshot = self.task_dir / snapshot_relative
            # 创建快照父目录。
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            # 保存原始字节内容。
            snapshot.write_bytes(content)
        # 创建文件快照元数据。
        entry = SnapshotEntry(
            path=relative,
            created=created,
            snapshot_path=snapshot_relative.as_posix(),
            original_hash=_hash(content) if content is not None else "",
            expected_hash=_hash(content) if content is not None else "",
            original_mtime_ns=target.stat().st_mtime_ns if target.exists() else None,
        )
        # 将快照记录加入会话表。
        self.entries[relative] = entry
        # 持久化新增快照信息。
        self._save_manifest()
        # 返回快照记录。
        return entry

    def _relative(self, path: str) -> str:
        """实现 relative 对应的内部处理逻辑。"""
        # 将输入路径解析为绝对规范路径。
        # 例：project_root=C:\\work\\demo、path="src/app.py" 时，candidate 为
        # C:\\work\\demo\\src\\app.py；path="../secret.txt" 会被解析到项目外并拒绝。
        candidate = (self.project_root / path).resolve()
        try:
            # 返回相对于项目根目录的正斜杠路径。
            # 上例会得到 "src/app.py"，这样 Windows 和 Linux 的比较结果一致。
            return candidate.relative_to(self.project_root).as_posix()
        except ValueError as error:
            # 将越界路径转换为明确的中文异常。
            raise ValueError(f"路径不在项目目录内: {path}") from error

    def _save_manifest(self, *, reason: str = "") -> None:
        """持久化当前数据和状态。"""
        # 组装需要写入清单文件的会话数据。
        payload = {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "created_at": utc_now(),
            "status": self.status,
            "reason": reason,
            "files": [asdict(entry) for entry in self.entries.values()],
            "external_commands": self.external_commands,
        }
        # 以原子方式保存会话清单。
        _atomic_json(self.snapshot_root / "manifest.json", payload)


def _hash(content: bytes | None) -> str:
    """实现 hash 对应的内部处理逻辑。"""
    # 对内容进行 SHA-256 哈希，空内容使用空字节串。
    return hashlib.sha256(content or b"").hexdigest()


def _atomic_json(path: Path, value: dict) -> None:
    """实现 atomic_json 对应的内部处理逻辑。"""
    # 确保清单目标目录存在。
    path.parent.mkdir(parents=True, exist_ok=True)
    # 在目标文件旁创建临时文件。
    temporary = path.with_suffix(path.suffix + ".tmp")
    # 将格式化后的 JSON 写入临时文件。
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    # 用临时文件替换正式文件，避免写入中断留下半文件。
    temporary.replace(path)

