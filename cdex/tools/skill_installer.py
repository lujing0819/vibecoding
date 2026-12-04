"""搜索并安装用户级 Agent skill。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from cdex.paths import USER_SKILLS_ROOT


_OWNER_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SKILL_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")


class SkillSearchInput(BaseModel):
    """skill 搜索参数。"""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=128, description="skill 搜索关键词")


class SkillInstallInput(BaseModel):
    """skill 安装参数。"""

    model_config = ConfigDict(extra="forbid")

    owner_repo: str = Field(
        min_length=3,
        max_length=200,
        description="GitHub 仓库，例如 vercel-labs/agent-skills",
    )
    skill_name: str = Field(
        min_length=1,
        max_length=100,
        description="仓库中的 skill 目录名，例如 frontend-design",
    )


def _npx_command() -> str:
    """返回当前平台的 npx 可执行文件名。"""
    return "npx.cmd" if sys.platform == "win32" else "npx"


def _run_skills_cli(arguments: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """运行 skills-cn，并保留标准输出和错误输出供模型判断。"""
    return subprocess.run(
        [_npx_command(), "skills-cn", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env={**os.environ, "npm_config_yes": "true"},
    )


def _safe_skill_path(skill_name: str) -> Path:
    """校验目录名并返回用户 skill 根目录下的目标路径。"""
    if not _SKILL_NAME.fullmatch(skill_name):
        raise ValueError("skill_name 必须以小写字母开头，只能包含小写字母、数字和分隔短横线")
    target = (USER_SKILLS_ROOT / skill_name).resolve()
    root = USER_SKILLS_ROOT.resolve()
    if target.parent != root:
        raise ValueError("skill_name 不能包含路径穿越")
    return target


def _copy_installed_skill(skill_name: str, target: Path) -> bool:
    """从 skills CLI 的常见全局目录复制已安装 skill 到 cdex 目录。"""
    candidates = [
        Path.home() / ".agents" / "skills" / skill_name,
        Path.home() / ".codex" / "skills" / skill_name,
        Path.home() / ".claude" / "skills" / skill_name,
    ]
    source = next(
        (candidate for candidate in candidates if (candidate / "SKILL.md").is_file()),
        None,
    )
    if source is None:
        return False
    shutil.copytree(source, target)
    return True


def create_skill_installer_tools() -> list[BaseTool]:
    """创建 skill 搜索和安装工具。"""

    @tool(args_schema=SkillSearchInput)
    def search_skill(query: str) -> str:
        """根据关键词搜索可用的 skill。"""
        try:
            result = _run_skills_cli(["find", query], timeout=60)
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"搜索失败：{error}"
        output = (result.stdout or "").strip() or (result.stderr or "").strip()
        return output or f"搜索命令退出码：{result.returncode}"

    @tool(args_schema=SkillInstallInput)
    def install_skill(owner_repo: str, skill_name: str) -> dict[str, Any]:
        """安装指定 GitHub 仓库中的 skill 到 ~/.cdex/skills。"""
        if not _OWNER_REPO.fullmatch(owner_repo):
            return {"status": "error", "reason": "owner_repo 必须是 owner/repo 格式"}
        try:
            target = _safe_skill_path(skill_name)
        except ValueError as error:
            return {"status": "error", "reason": str(error)}
        if target.exists():
            return {"status": "error", "reason": f"目标 skill 已存在：{target}"}
        USER_SKILLS_ROOT.mkdir(parents=True, exist_ok=True)
        try:
            result = _run_skills_cli(
                ["add", owner_repo, "--skill", skill_name, "-g", "-y"],
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"status": "error", "reason": f"安装命令失败：{error}"}
        if result.returncode != 0:
            return {
                "status": "error",
                "reason": "skills-cn 安装失败",
                "stdout": (result.stdout or "")[-4000:],
                "stderr": (result.stderr or "")[-4000:],
            }
        try:
            copied = _copy_installed_skill(skill_name, target)
        except OSError as error:
            return {"status": "error", "reason": f"复制 skill 失败：{error}"}
        if not copied:
            return {
                "status": "error",
                "reason": "命令成功但未找到生成的 SKILL.md",
                "stdout": (result.stdout or "")[-4000:],
            }
        return {
            "status": "ok",
            "owner_repo": owner_repo,
            "skill_name": skill_name,
            "path": str(target),
            "output": (result.stdout or "")[-4000:],
        }

    return [search_skill, install_skill]

