"""提供无 LLM、无 Agent、无文件写入的 Docker 沙箱命令执行工具。"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from cdex.tools.contracts import result


class CodeToolInput(BaseModel):
    """定义 Docker 沙箱执行命令的结构化输入。"""

    model_config = ConfigDict(extra="forbid")

    command: str = Field(
        min_length=1,
        description="沙箱执行命令，必须明确点名 workspace 中已经落盘的必要文件",
    )
    timeout: int = Field(default=120, ge=1, le=600)


def create_code_tool(backend: Any) -> BaseTool:
    """创建绑定指定 Docker backend 的纯命令执行工具。"""

    @tool("code_tool", args_schema=CodeToolInput)
    def code_tool(command: str, timeout: int = 120) -> dict[str, Any]:
        """在 Docker 沙箱运行 workspace 中已经落盘的代码。

        本工具是纯执行器：没有 LLM、Agent、自主循环和文件写入能力，不生成、创建、
        修改、覆盖或删除任何 workspace 文件。需要创建或修改代码时，主 Agent应先使用
        ``write_file`` / ``edit_file`` 将完整代码落盘，再调用本工具执行验证命令。

        对于只运行已有 Python 的请求，主 Agent先看命令表面。命令表面没有明确副作用时
        必须优先调用 ``local_execute``，由其 AST 检查源码深层副作用；不得因为模型不确定
        就直接选择沙箱。只有命令明确包含写入、删除、重定向、配置/环境修改、数据库、
        网络或子进程等副作用，或者 ``local_execute`` 返回 ``sandbox_required`` 时，才调用
        本工具。

        ``command`` 必须明确点名 workspace 中已存在的必要文件。Docker backend 只暂存
        命令点名的项目文件，不传入整个目录、长期记忆、凭据或无关内容。返回
        ``status=ok`` 表示沙箱命令退出码为零；``failed`` 表示执行或命令失败，输出位于
        ``detail.output``。工具成功后主 Agent应基于执行结果回答，不要重复调用。
        """
        try:
            execution = backend.execute(command, timeout=timeout)
        except Exception as error:
            return result(
                status="failed",
                reason="sandbox_execution_failed",
                detail={"command": command, "error": str(error)},
            )

        exit_code = int(getattr(execution, "exit_code", 1))
        output = str(getattr(execution, "output", ""))
        return result(
            status="ok" if exit_code == 0 else "failed",
            reason="" if exit_code == 0 else "sandbox_command_failed",
            detail={"command": command, "exit_code": exit_code, "output": output},
        )

    return code_tool
