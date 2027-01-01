"""统一声明 ~/.cdex 用户配置、提示词、记忆和工作区数据路径。"""

import hashlib
from pathlib import Path


USER_DATA_ROOT = Path.home() / ".cdex"
ENV_PATH = USER_DATA_ROOT / ".env"
CONFIG_PATH = USER_DATA_ROOT / "config.json"
MCP_CONFIG_PATH = USER_DATA_ROOT / "mcp_config.json"
PROMPTS_ROOT = USER_DATA_ROOT / "prompts"
SYSTEM_SKILLS_ROOT = Path(__file__).resolve().parent / "skills"
USER_SKILLS_ROOT = USER_DATA_ROOT / "skills"
RSI_SKILLS_ROOT = USER_DATA_ROOT / "rsi_skills"
MEMORY_ROOT = USER_DATA_ROOT / "memory"
TRACE_ROOT = USER_DATA_ROOT / "trace"
MODEL_USAGE_LOG_PATH = USER_DATA_ROOT / "model_usage.jsonl"
SANDBOX_ROOT = USER_DATA_ROOT / "sandbox"
MEMORY_DATABASE_PATH = USER_DATA_ROOT / "memory.db"
MEMORY_PROMPT_PATH = MEMORY_ROOT / "memory_prompt.md"
PERSONALIZED_MEMORY_PROMPT_PATH = USER_DATA_ROOT / "personalized_memory_prompt.md"
PERSONALIZED_MEMORY_STATE_PATH = USER_DATA_ROOT / "personalized_memory_prompt_state.json"
WORKSPACE_ROOT = USER_DATA_ROOT / "workspace"


def workspace_data_root(project_root: str | Path) -> Path:
    """返回稳定且不会因同名项目冲突的工作区处理目录。"""
    root = Path(project_root).resolve()
    normalized = str(root).casefold().encode("utf-8")
    digest = hashlib.sha256(normalized).hexdigest()[:12]
    safe_name = "".join(
        character if character.isalnum() or character in {"-", "_"} else "_"
        for character in root.name
    ).strip("_")
    return WORKSPACE_ROOT / f"{safe_name or 'workspace'}-{digest}"
