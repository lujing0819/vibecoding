"""集中定义并加载 cdex 的用户配置、项目覆盖配置和外部服务参数。"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cdex.paths import CONFIG_PATH, ENV_PATH, MCP_CONFIG_PATH, workspace_data_root


class ConfigurationError(ValueError):
    """Raised when the agent configuration is missing or invalid."""


PROJECT_CONFIG_FILENAME = ".codex.json"
WORKSPACE_CONFIG_FILENAME = "config.json"
PROJECT_CONFIG_TEMPLATE = {
    "_comment": [
        "这是当前 workspace 的 cdex 项目配置文件。",
        "system_prompt 只从本文件读取，不会读取 ~/.cdex/config.json 中的同名字段。",
        "请把项目特有的技术栈、编码约束和验收要求填写到 system_prompt。",
        "JSON 不支持 // 注释，因此说明文字使用 _comment 字段保存。",
    ],
    "system_prompt": "",
    "approval": {
        "auto_approve_workspace_edits": True,
        "timeout_seconds": 300,
    },
}


@dataclass(frozen=True, slots=True)
class ModelConfig:
    """保存 ModelConfig 对应的不可变配置。"""
    model_name: str
    api_key: str
    base_url: str = "https://api.openai.com/v1"
    temperature: float = 0.0
    embedding_model: str = "qwen3.7-text-embedding-flash"
    rerank_model: str = "qwen3-rerank"
    rerank_base_url: str = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"


@dataclass(frozen=True, slots=True)
class SearchConfig:
    """保存 SearchConfig 对应的不可变配置。"""
    api_key: str | None = None
    base_url: str = "https://api.deepseek.com"
    timeout_seconds: float = 20.0


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    """保存 MCPServerConfig 对应的不可变配置。"""
    transport: str = "stdio"
    command: str | None = None
    url: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    cwd: Path | None = None
    enabled: bool = True
    timeout_seconds: float = 10.0


@dataclass(frozen=True, slots=True)
class MCPConfig:
    """保存 MCPConfig 对应的不可变配置。"""
    servers: dict[str, MCPServerConfig] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TaskConfig:
    """保存 TaskConfig 对应的不可变配置。"""
    snapshot_retention_days: int = 7
    max_open_sessions: int = 1
    require_plan_confirmation: bool = True
    fast_path_enabled: bool = True
    undo_stack_size: int = 50
    external_side_effect_warning: bool = True
    retry_limit: int = 3


@dataclass(frozen=True, slots=True)
class GoalConfig:
    max_attempts: int = 5


@dataclass(frozen=True, slots=True)
class ApprovalConfig:
    auto_approve_workspace_edits: bool = True
    timeout_seconds: float = 300.0


@dataclass(frozen=True, slots=True)
class FileReadConfig:
    """保存 FileReadConfig 对应的不可变配置。"""
    direct_max_tokens: int = 3000
    medium_max_tokens: int = 10000


@dataclass(frozen=True, slots=True)
class ContextCompressionConfig:
    """保存 ContextCompressionConfig 对应的不可变配置。"""
    total_tokens: int = 50000
    token_threshold: float = 0.2
    keep_recent_turns: int = 3

    @property
    def trigger_tokens(self) -> int:
        """返回按总 token 数和触发比例计算出的压缩阈值。"""
        return max(1, int(self.total_tokens * self.token_threshold))


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """保存 AgentConfig 对应的不可变配置。"""
    model: ModelConfig
    project_root: Path
    search: SearchConfig = field(default_factory=SearchConfig)
    mcp: MCPConfig = field(default_factory=MCPConfig)
    task: TaskConfig = field(default_factory=TaskConfig)
    goal: GoalConfig = field(default_factory=GoalConfig)
    approval: ApprovalConfig = field(default_factory=ApprovalConfig)
    file_read: FileReadConfig = field(default_factory=FileReadConfig)
    context_compression: ContextCompressionConfig = field(
        default_factory=ContextCompressionConfig
    )
    system_prompt: str | None = None
    debug: bool = False


def load_config(
    project_root: str | Path | None = None,
    *,
    env_path: str | Path | None = None,
    mcp_path: str | Path | None = None,
) -> AgentConfig:
    """加载并返回所需数据。"""
    root = Path(project_root or Path.cwd()).resolve()
    user_data = _read_json(CONFIG_PATH)
    workspace_config = workspace_data_root(root) / WORKSPACE_CONFIG_FILENAME
    legacy_project_config = root / PROJECT_CONFIG_FILENAME
    project_data = _read_json(
        workspace_config if workspace_config.is_file() else legacy_project_config
    )
    merged = _deep_merge(user_data, project_data)
    selected_env_path = Path(env_path) if env_path else ENV_PATH
    selected_env = _read_env(selected_env_path)
    global_env = _read_env(ENV_PATH) if selected_env_path.resolve() != ENV_PATH.resolve() else {}
    env = selected_env
    mcp_env = {**global_env, **selected_env}
    mcp_warnings: list[str] = []
    try:
        mcp_data = _read_json(Path(mcp_path) if mcp_path else MCP_CONFIG_PATH)
    except ConfigurationError as error:
        mcp_data = {}
        mcp_warnings.append(f"MCP 配置文件无效，已跳过全部 MCP：{error}")

    model_name = env.get("MODEL")
    api_key = env.get("BAILIAN_API_KEY") or env.get("OPENAI_API_KEY")
    base_url = env.get("BAILIAN_BASE_URL") or env.get("OPENAI_BASE_URL")

    missing = [name for name, value in (("model_name", model_name), ("api_key", api_key)) if not value]
    if missing:
        fields = ", ".join(missing)
        raise ConfigurationError(
            f"缺少模型配置: {fields}。请在 {ENV_PATH} 中配置 MODEL、BAILIAN_API_KEY 和 BAILIAN_BASE_URL。"
        )
    if not base_url:
        raise ConfigurationError(f"缺少模型配置: base_url。请在 {ENV_PATH} 中配置 BAILIAN_BASE_URL。")
    if not str(base_url).startswith(("http://", "https://")):
        raise ConfigurationError("llm.base_url 必须是 http:// 或 https:// URL")

    return AgentConfig(
        model=ModelConfig(
            model_name=str(model_name),
            api_key=str(api_key),
            base_url=str(base_url).rstrip("/"),
            temperature=float(env.get("MODEL_TEMPERATURE", "0")),
            embedding_model=env.get(
                "BAILIAN_EMBEDDING_MODEL", "qwen3.7-text-embedding-flash"
            ),
            rerank_model=env.get("BAILIAN_RERANK_MODEL", "qwen3-rerank"),
            rerank_base_url=env.get(
                "BAILIAN_RERANK_BASE_URL",
                "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
            ),
        ),
        project_root=root,
        search=SearchConfig(
            api_key=env.get("DEEPSEEK_API_KEY"),
            base_url=env.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/"),
            timeout_seconds=float(env.get("DEEPSEEK_SEARCH_TIMEOUT", "20")),
        ),
        mcp=_parse_mcp_config(mcp_data, root, mcp_env, mcp_warnings),
        task=_parse_task_config(merged.get("task", {})),
        goal=_parse_goal_config(merged.get("goal", {})),
        approval=_parse_approval_config(merged.get("approval", {})),
        file_read=_parse_file_read_config(merged.get("file_read", {})),
        context_compression=_parse_context_compression_config(
            merged.get("context_compression", {})
        ),
        system_prompt=_project_system_prompt(project_data),
        debug=bool(merged.get("debug", False)),
    )


def ensure_project_config(project_root: str | Path) -> Path:
    """在用户数据目录中创建或迁移工作区配置。"""
    root = Path(project_root).resolve()
    path = workspace_data_root(root) / WORKSPACE_CONFIG_FILENAME
    if path.exists():
        if not path.is_file():
            raise ConfigurationError(f"项目配置路径不是文件: {path}")
        return path
    legacy_path = root / PROJECT_CONFIG_FILENAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if legacy_path.is_file():
            shutil.copyfile(legacy_path, path)
        else:
            path.write_text(
                json.dumps(PROJECT_CONFIG_TEMPLATE, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except OSError as error:
        raise ConfigurationError(f"无法创建项目配置模板 {path}: {error}") from error
    return path


def _project_system_prompt(project_data: dict[str, Any]) -> str | None:
    """只接受项目配置中的非空 system_prompt 字符串。"""
    value = project_data.get("system_prompt")
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ConfigurationError(".codex.json 的 system_prompt 必须是字符串")
    return value.strip() or None


def _parse_task_config(value: Any) -> TaskConfig:
    """解析输入并返回结构化结果。"""
    if not isinstance(value, dict):
        raise ConfigurationError("task 配置必须是 JSON 对象")
    config = TaskConfig(**value)
    if config.snapshot_retention_days < 0 or config.max_open_sessions < 1:
        raise ConfigurationError("task 保留天数不能为负，最大会话数必须大于零")
    if config.undo_stack_size < 1 or config.retry_limit < 1:
        raise ConfigurationError("task 撤销栈和重试上限必须大于零")
    return config


def _parse_goal_config(value: Any) -> GoalConfig:
    if not isinstance(value, dict):
        raise ConfigurationError("goal 配置必须是 JSON 对象")
    config = GoalConfig(**value)
    if type(config.max_attempts) is not int or config.max_attempts < 1:
        raise ConfigurationError("goal.max_attempts 必须是大于零的整数")
    return config


def _parse_approval_config(value: Any) -> ApprovalConfig:
    if not isinstance(value, dict):
        raise ConfigurationError("approval 配置必须是 JSON 对象")
    config = ApprovalConfig(**value)
    if type(config.auto_approve_workspace_edits) is not bool:
        raise ConfigurationError("approval.auto_approve_workspace_edits 必须是布尔值")
    if config.timeout_seconds <= 0:
        raise ConfigurationError("approval.timeout_seconds 必须大于零")
    return config


def _parse_file_read_config(value: Any) -> FileReadConfig:
    """解析输入并返回结构化结果。"""
    if not isinstance(value, dict):
        raise ConfigurationError("file_read 配置必须是 JSON 对象")
    config = FileReadConfig(**value)
    if config.direct_max_tokens < 1:
        raise ConfigurationError("file_read.direct_max_tokens 必须大于零")
    if config.medium_max_tokens <= config.direct_max_tokens:
        raise ConfigurationError("file_read.medium_max_tokens 必须大于 direct_max_tokens")
    return config


def _parse_context_compression_config(value: Any) -> ContextCompressionConfig:
    """解析输入并返回结构化结果。"""
    if not isinstance(value, dict):
        raise ConfigurationError("context_compression 配置必须是 JSON 对象")
    config = ContextCompressionConfig(**value)
    if config.total_tokens < 1:
        raise ConfigurationError("context_compression.total_tokens 必须大于零")
    if not 0 < config.token_threshold <= 1:
        raise ConfigurationError(
            "context_compression.token_threshold 必须是大于零且不超过 1 的比例"
        )
    if config.keep_recent_turns < 0:
        raise ConfigurationError("context_compression.keep_recent_turns 不能为负")
    return config


def _parse_mcp_config(
    data: Any,
    root: Path,
    dotenv: dict[str, str],
    initial_warnings: list[str] | None = None,
) -> MCPConfig:
    """解析输入并返回结构化结果。"""
    if data is None:
        return MCPConfig(warnings=tuple(initial_warnings or ()))
    if not isinstance(data, dict):
        return MCPConfig(warnings=tuple([*(initial_warnings or ()), "mcp 配置必须是 JSON 对象"]))
    raw_servers = data.get("servers", data)
    if not isinstance(raw_servers, dict):
        return MCPConfig(warnings=tuple([*(initial_warnings or ()), "mcp.servers 必须是 JSON 对象"]))

    servers: dict[str, MCPServerConfig] = {}
    warnings = list(initial_warnings or ())
    available_env = {**os.environ, **dotenv}
    for name, raw in raw_servers.items():
        try:
            server_name, server_config = _parse_mcp_server(name, raw, root, available_env)
        except (ConfigurationError, TypeError, ValueError) as error:
            warnings.append(f"MCP server {name!r} 配置无效，已跳过：{error}")
            continue
        servers[server_name] = server_config
    return MCPConfig(servers=servers, warnings=tuple(warnings))


def _parse_mcp_server(
    name: Any,
    raw: Any,
    root: Path,
    available_env: dict[str, str],
) -> tuple[str, MCPServerConfig]:
    """校验一个 MCP server；错误由上层转换为 warning 并跳过。"""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ConfigurationError(f"无效的 MCP server 名称: {name!r}")
    if not isinstance(raw, dict):
        raise ConfigurationError(f"MCP server {name} 的配置必须是 JSON 对象")
    transport = str(raw.get("transport", "stdio"))
    if transport not in {"stdio", "streamable_http"}:
        raise ConfigurationError(f"MCP server {name} 暂不支持 transport={transport!r}")
    command = raw.get("command")
    url = raw.get("url")
    enabled = bool(raw.get("enabled", not raw.get("disabled", False)))
    if transport == "stdio" and enabled and (not isinstance(command, str) or not command.strip()):
        raise ConfigurationError(f"MCP server {name} 缺少 command")
    if transport == "streamable_http" and enabled and (
        not isinstance(url, str) or not url.startswith(("http://", "https://"))
    ):
        raise ConfigurationError(f"MCP server {name} 缺少有效 url")
    args = raw.get("args", [])
    raw_env = raw.get("env", {})
    raw_headers = raw.get("headers", {})
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        raise ConfigurationError(f"MCP server {name} 的 args 必须是字符串数组")
    if not isinstance(raw_env, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in raw_env.items()
    ):
        raise ConfigurationError(f"MCP server {name} 的 env 必须是字符串对象")
    if not isinstance(raw_headers, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in raw_headers.items()
    ):
        raise ConfigurationError(f"MCP server {name} 的 headers 必须是字符串对象")
    cwd_value = raw.get("cwd")
    cwd = (root / cwd_value).resolve() if isinstance(cwd_value, str) else root
    return name, MCPServerConfig(
        transport=transport,
        command=command.strip() if isinstance(command, str) else None,
        url=url.strip() if isinstance(url, str) else None,
        args=tuple(_expand_env(item, available_env, name) for item in args),
        env={key: _expand_env(value, available_env, name) for key, value in raw_env.items()},
        headers={key: _expand_env(value, available_env, name) for key, value in raw_headers.items()},
        cwd=cwd,
        enabled=enabled,
        timeout_seconds=float(raw.get("timeout_seconds", 10)),
    )


def _expand_env(value: str, env: dict[str, str], server: str) -> str:
    """实现 expand_env 对应的内部处理逻辑。"""
    def replace(match: re.Match[str]) -> str:
        """实现 replace 对应的内部处理逻辑。"""
        key = match.group(1)
        if key not in env:
            raise ConfigurationError(f"MCP server {server} 引用了未配置的环境变量 {key}")
        return env[key]

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", replace, value)


def _read_env(path: Path) -> dict[str, str]:
    """读取、校验并返回目标内容。"""
    if not path.exists():
        raise ConfigurationError(f"找不到环境配置文件: {path}")
    values: dict[str, str] = {}
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ConfigurationError(f"{path}:{line_number} 不是有效的 KEY=VALUE 配置")
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key] = value
    return values


def _read_json(path: Path) -> dict[str, Any]:
    """读取、校验并返回目标内容。"""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ConfigurationError(f"无法读取配置文件 {path}: {error}") from error
    if not isinstance(data, dict):
        raise ConfigurationError(f"配置文件 {path} 的顶层必须是 JSON 对象")
    return data


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """实现 deep_merge 对应的内部处理逻辑。"""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result

