"""管理文件编辑快照、冲突检测、撤销、提交和回滚。"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import uuid4

from cdex.tools.contracts import result

from .models import utc_now


@dataclass(slots=True)
class SnapshotEntry:
    """封装 SnapshotEntry 相关状态与操作。"""
    path: str
    created: bool
    snapshot_path: str
    original_hash: str = ""
    expected_hash: str = ""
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
        self.project_root = Path(project_root).resolve()
        self.task_dir = Path(task_dir).resolve()
        self.task_id = task_id
        self.session_id = session_id or f"edit_{uuid4().hex}"
        self.allowed_files = {self._relative(path) for path in files_to_change}
        self.undo_stack_size = undo_stack_size
        self.entries: dict[str, SnapshotEntry] = {}
        self.undo_stack: list[tuple[str, bytes | None, bytes | None]] = []
        self.external_commands: list[str] = []
        self.status = "open"
        self.snapshot_root = self.task_dir / "snapshot"
        self.snapshot_root.mkdir(parents=True, exist_ok=True)
        self._save_manifest()

    def write_bytes(self, path: str, content: bytes) -> dict:
        """写入目标内容并维护相关状态。"""
        if self.status != "open":
            return result("failed", reason="session_not_open")
        try:
            relative = self._relative(path)
        except ValueError as error:
            return result("denied", reason="path_outside_project", detail={"error": str(error)})
        if relative not in self.allowed_files:
            return result("denied", reason="file_not_in_plan", detail={"path": relative})
        target = self.project_root / relative
        entry = self._snapshot(relative, target)
        current = target.read_bytes() if target.exists() else None
        current_hash = _hash(current) if current is not None else ""
        if current_hash != entry.expected_hash:
            return result(
                "failed",
                reason="file_conflict",
                retryable=True,
                detail={"path": relative},
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        self.undo_stack.append((relative, current, content))
        self.undo_stack = self.undo_stack[-self.undo_stack_size :]
        entry.expected_hash = _hash(content)
        self._save_manifest()
        return result("ok", detail={"path": relative, "session_id": self.session_id})

    def write_text(self, path: str, content: str, *, encoding: str = "utf-8") -> dict:
        """写入目标内容并维护相关状态。"""
        return self.write_bytes(path, content.encode(encoding))

    def record_external_command(self, command: str) -> None:
        """实现 record_external_command 对应的内部处理逻辑。"""
        self.external_commands.append(command)
        self._save_manifest()

    def undo(self) -> dict:
        """实现 undo 对应的内部处理逻辑。"""
        if not self.undo_stack:
            return result("failed", reason="undo_stack_empty")
        relative, before, after = self.undo_stack[-1]
        target = self.project_root / relative
        current = target.read_bytes() if target.exists() else None
        if current != after:
            return result("failed", reason="file_conflict", retryable=True, detail={"path": relative})
        self.undo_stack.pop()
        if before is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(before)
        self.entries[relative].expected_hash = _hash(before) if before is not None else ""
        self._save_manifest()
        return result("ok", detail={"path": relative, "session_id": self.session_id})

    def commit(self) -> dict:
        """实现 commit 对应的内部处理逻辑。"""
        if self.status != "open":
            return result("failed", reason="session_not_open")
        self.status = "committed"
        self._save_manifest()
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
        restored = 0
        deleted = 0
        failures: list[dict[str, str]] = []
        for relative, entry in self.entries.items():
            target = self.project_root / relative
            try:
                if entry.created:
                    target.unlink(missing_ok=True)
                    deleted += 1
                else:
                    snapshot = self.task_dir / entry.snapshot_path
                    if not snapshot.exists():
                        raise FileNotFoundError(str(snapshot))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(snapshot, target)
                    restored += 1
            except OSError as error:
                failures.append({"path": relative, "error": str(error)})
        self.status = "rolled_back"
        self.undo_stack.clear()
        self._save_manifest(reason=reason)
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
        return result("failed" if failures else "ok", reason="partial_rollback" if failures else "", detail=detail)

    def _snapshot(self, relative: str, target: Path) -> SnapshotEntry:
        """实现 snapshot 对应的内部处理逻辑。"""
        if relative in self.entries:
            return self.entries[relative]
        created = not target.exists()
        content = None if created else target.read_bytes()
        snapshot_relative = Path("snapshot") / relative
        if content is not None:
            snapshot = self.task_dir / snapshot_relative
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_bytes(content)
        entry = SnapshotEntry(
            path=relative,
            created=created,
            snapshot_path=snapshot_relative.as_posix(),
            original_hash=_hash(content) if content is not None else "",
            expected_hash=_hash(content) if content is not None else "",
            original_mtime_ns=target.stat().st_mtime_ns if target.exists() else None,
        )
        self.entries[relative] = entry
        self._save_manifest()
        return entry

    def _relative(self, path: str) -> str:
        """实现 relative 对应的内部处理逻辑。"""
        candidate = (self.project_root / path).resolve()
        try:
            return candidate.relative_to(self.project_root).as_posix()
        except ValueError as error:
            raise ValueError(f"路径不在项目目录内: {path}") from error

    def _save_manifest(self, *, reason: str = "") -> None:
        """持久化当前数据和状态。"""
        payload = {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "created_at": utc_now(),
            "status": self.status,
            "reason": reason,
            "files": [asdict(entry) for entry in self.entries.values()],
            "external_commands": self.external_commands,
        }
        _atomic_json(self.snapshot_root / "manifest.json", payload)


def _hash(content: bytes | None) -> str:
    """实现 hash 对应的内部处理逻辑。"""
    return hashlib.sha256(content or b"").hexdigest()


def _atomic_json(path: Path, value: dict) -> None:
    """实现 atomic_json 对应的内部处理逻辑。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)

