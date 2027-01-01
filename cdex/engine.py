"""cdex 核心 Agent 引擎：装配模型、工具、中间件与状态图，并对外提供调用接口。"""

# 延迟解析类型注解，避免类型之间存在前向引用时在模块导入阶段报错。
from __future__ import annotations

# Iterator 表示流式接口返回的迭代器；Sequence 表示只读语义的消息或工具序列。
from collections.abc import Callable, Iterator, Sequence
# Path 用于统一处理 Windows 与 POSIX 文件路径。
from pathlib import Path
# Any 用于标注 Deep Agents 编译图这类缺少稳定公开泛型类型的对象。
from typing import Any
# uuid4 用于生成互不冲突的会话线程 ID 和用户消息 ID。
from uuid import uuid4

# create_deep_agent 负责把模型、工具、中间件和状态存储编译成可执行 Agent 图。
from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend
from deepagents.middleware.skills import SkillsMiddleware
# ProjectBackend 将 Deep Agents 的文件工具绑定到项目目录，并在 Docker/WSL 中执行命令。
from deepagents_docker import DockerError
# AIMessage、HumanMessage 是 LangChain 标准消息类型；BaseMessage 用于通用消息处理。
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
# BaseTool 是外部注入工具必须遵循的 LangChain 基础接口。
from langchain_core.tools import BaseTool
# InMemorySaver 为同一个 thread_id 保存当前进程内的多轮会话状态。
from langgraph.checkpoint.memory import InMemorySaver

# AgentConfig 描述完成校验后的配置；load_config 负责从环境和配置文件加载配置。
from cdex.config import AgentConfig, ConfigurationError, ensure_project_config, load_config
from cdex.events import EventDispatcher
# ConversationDatabase 负责 SQLite 持久化；中间件负责拦截 LLM 输入与输出。
from cdex.context import (
    ApprovalMiddleware,
    AsyncContextCompressionMiddleware,
    CodeToolCompletionMiddleware,
    DynamicWorkspaceContextMiddleware,
    DynamicRuntimeContextMiddleware,
)
from cdex.approval import ApprovalProvider, DenyApprovalProvider
from cdex.memory import ConversationDatabase, ConversationRecordingMiddleware, MemoryScheduler
# 默认数据库路径指向 ~/.cdex/memory.db。
from cdex.memory.middleware import DEFAULT_DATABASE_PATH
from cdex.mcp import MCPManager
from cdex.model import create_chat_model
from cdex.paths import MEMORY_PROMPT_PATH, RSI_SKILLS_ROOT, SYSTEM_SKILLS_ROOT, USER_SKILLS_ROOT
# PromptLoader 负责确定性拼装 system、user 和 memory 多层提示词。
from cdex.prompts import PromptLoader
from cdex.prompts.loader import WORKSPACE_PROMPT_BOUNDARY, WORKSPACE_PROMPT_END_BOUNDARY
from cdex.safeguard import check_query
from cdex.sandbox_backend import ProjectBackend, ProjectDockerBackend, ReviewFilesystemBackend, SkillIndexBackend
from cdex.wsl_sandbox import WslSandboxError
# build_agent_tools 是 cdex/tools 的唯一装配入口，返回主 Agent 的完整工具列表。
from cdex.tools import build_agent_tools
# Embedder 是语义检索所需批量向量化函数的类型别名。
from cdex.tools.semantic_search import Embedder
# Transport 是 DeepSeek 搜索 HTTP 传输函数的类型，便于替换和测试。
from cdex.tools.web_search import Transport
from cdex.trace import log_trace_failure, submit_trace, trace_messages


# 默认记忆路由提示词位于 ~/.cdex/memory/memory_prompt.md。
# 使用 __file__ 定位可避免启动命令所在目录不同导致相对路径失效。
DEFAULT_MEMORY_PROMPT = MEMORY_PROMPT_PATH


class AgentEngine:
    """面向应用层的 Agent 引擎，封装已编译的 Deep Agents 执行图。"""

    def __init__(
        self,
        graph: Any,
        thread_id: str | None = None,
        memory_scheduler: MemoryScheduler | None = None,
        conversation_database: ConversationDatabase | None = None,
        startup_warnings: Sequence[str] = (),
        mcp_manager: MCPManager | None = None,
        sandbox: ProjectBackend | None = None,
        compression_middleware: AsyncContextCompressionMiddleware | None = None,
        event_dispatcher: EventDispatcher | None = None,
        record_trace: bool = False,
        project_root: Path | None = None,
        approval_provider: ApprovalProvider | None = None,
    ) -> None:
        """保存执行图，并确定后续多轮调用共同使用的线程 ID。"""
        # 执行图包含模型循环、工具调用、中间件以及会话状态机。
        self._graph = graph
        # 调用方可恢复指定线程；未指定时创建新的独立会话线程。
        self.thread_id = thread_id or uuid4().hex
        # 调度器只在一轮回答完成后检查阈值，不参与模型和工具执行循环。
        self._memory_scheduler = memory_scheduler
        self._conversation_database = conversation_database
        self.startup_warnings = tuple(startup_warnings)
        self._mcp_manager = mcp_manager
        self._sandbox = sandbox
        self._compression_middleware = compression_middleware
        self._event_dispatcher = event_dispatcher or EventDispatcher()
        self._record_trace = record_trace
        self._project_root = project_root
        self._approval_provider = approval_provider
        # 最近一次完整图状态同时作为特殊指令读取上下文的可靠回退。
        self._conversation_messages: list[BaseMessage] = []

    def close(self) -> None:
        """释放当前对象持有的资源。"""
        if self._compression_middleware is not None:
            self._compression_middleware.close()
        if self._mcp_manager is not None:
            self._mcp_manager.close()
        if self._sandbox is not None:
            self._sandbox.close()
        if self._approval_provider is not None:
            self._approval_provider.close()

    def context_usage(self) -> dict[str, int | float]:
        """返回当前会话最近一次模型请求的上下文 token 使用情况。"""
        if self._compression_middleware is None:
            return {
                "used_tokens": 0,
                "total_tokens": 0,
                "usage_ratio": 0.0,
                "trigger_tokens": 0,
            }
        return self._compression_middleware.usage()

    def invoke(
        self,
        message: str,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        trace_sink: Callable[[dict[str, Any]], None] | None = None,
        trace_enabled: bool = True,
    ) -> str:
        """同步执行一轮 Agent，并返回最后一条 AI 文本消息。

        message 是本轮用户输入；progress_callback 接收执行进度；trace_sink 接收完整追踪；
        trace_enabled 控制本轮是否记录追踪。
        """
        # 去掉首尾空白后没有内容的输入不进入模型，也不会创建任务。
        if not message.strip():
            raise ValueError("message 不能为空")
        message = str(check_query(message))
        # 优先处理 /clear、/compress 等本地指令，避免把它们交给 Agent。
        command_result = self._run_special_command(message)
        # 本地指令已有结果时直接返回，不启动普通对话流程。
        if command_result is not None:
            return command_result
        plan_task = plan_command_task(message)
        plan_mode = plan_task is not None
        if plan_task is not None:
            message = plan_task
        # 为本轮请求登记任务上下文；真正的 TaskManager 会在首次改文件时创建。
        if self._sandbox is not None and hasattr(self._sandbox, "begin_task"):
            # 组合线程 ID 与随机 ID，保证同一会话的不同任务各有独立记录。
            self._sandbox.begin_task(message, f"{self.thread_id}-{uuid4().hex}")
        # 给本轮用户消息分配唯一 ID，供数据库去重和 trace 定位。
        user_message_id = f"usr_{uuid4().hex}"
        # 把用户输入包装为图执行器要求的消息状态。
        payload = {"messages": [HumanMessage(content=message, id=user_message_id)]}
        # 开始本轮审批作用域，让工具请求只使用本轮的批准结果。
        if self._approval_provider is not None:
            self._approval_provider.begin_request()
        # 默认视为未完成；图抛错时 finally 会据此触发编辑事务回滚。
        completed = False
        try:
            # 在图执行期间绑定进度回调，使工具事件能返回给调用方。
            with self._event_dispatcher.bind(progress_callback):
                # 支持流事件的图通过辅助方法收集进度和最终状态。
                if hasattr(self._graph, "stream"):
                    result = self._invoke_with_progress(payload, progress_callback, plan_mode=plan_mode)
                # 仅支持同步调用的图直接执行并读取结果。
                else:
                    result = self._graph.invoke(payload, config=self._run_config(plan_mode=plan_mode))
            # 只有图正常返回才标记完成；异常不会把部分修改当作成功。
            completed = True
        finally:
            # 无论图成功或失败，都关闭本轮审批作用域。
            if self._approval_provider is not None:
                self._approval_provider.end_request()
            # 完成时提交文件事务，失败时尝试回滚已记录的修改。
            if self._sandbox is not None and hasattr(self._sandbox, "finish_task"):
                task_result = self._sandbox.finish_task(success=completed)
                # 图虽已成功，但任务提交失败时不能继续返回成功答案。
                if completed and task_result is not None and task_result["status"] != "ok":
                    raise RuntimeError(f"任务提交失败：{task_result['reason']}")
        # 保存图返回的完整消息列表，供后续轮次和上下文处理使用。
        self._conversation_messages = list(result.get("messages", []))
        # 从完整消息中选出最后一条可读的 AI 文本作为本轮回答。
        answer = _last_text(result.get("messages", []))
        # 调用方允许时，记录本轮输入、输出及模型和工具事件。
        if trace_enabled:
            self._finish_trace(message, answer, list(result.get("messages", [])), user_message_id, trace_sink)
        # 仅把完整问答写入计数表，避免把中间模型调用误算为多轮。
        if self._conversation_database is not None:
            self._conversation_database.record_completed_turn(message, answer)
        # 回答已生成后再通知后台记忆调度器，不让记忆生成阻塞模型执行。
        if self._memory_scheduler is not None:
            self._memory_scheduler.notify()
        # 向 CLI、Web 或其他调用方返回最终文本。
        return answer

    def invoke_structured(self, message: str) -> Any:
        """运行独立审核图并返回其结构化响应。"""
        result = self._graph.invoke(
            {"messages": [HumanMessage(content=message, id=f"usr_{uuid4().hex}")]},
            config=self._run_config(),
        )
        return result.get("structured_response")

    def _run_special_command(self, message: str) -> str | None:
        """执行不进入模型上下文的斜杠指令。"""
        command = message.strip()
        if command == "/plan":
            return "用法：/plan <任务>"
        if command == "/clear":
            self.thread_id = uuid4().hex
            self._conversation_messages = []
            if self._compression_middleware is not None:
                self._compression_middleware.reset()
            return "上下文已清除。"
        if command == "/compress":
            if self._compression_middleware is None:
                return "当前未启用上下文压缩。"
            if not hasattr(self._graph, "get_state"):
                return "当前会话不支持主动压缩。"
            snapshot = self._graph.get_state(self._run_config())
            values = getattr(snapshot, "values", {}) or {}
            checkpoint_messages = list(values.get("messages", []))
            messages = max(
                (checkpoint_messages, self._conversation_messages),
                key=_human_message_count,
            )
            if not self._compression_middleware.compress_now(messages):
                if self._compression_middleware.has_summary():
                    return "历史上下文已经压缩，无需重复压缩。"
                turns = _human_message_count(messages)
                return f"当前检测到 {turns} 轮用户对话，没有足够的历史上下文可压缩。"
            return "上下文压缩已完成。"
        return None

    def _invoke_with_progress(
        self,
        payload: dict[str, list[HumanMessage]],
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        *,
        plan_mode: bool = False,
    ) -> dict[str, Any]:
        """执行状态流，并把工具调用及其结果实时打印到终端。"""
        result: dict[str, Any] = {}
        seen_message_ids: set[str] = set()
        mode = "plan模式" if plan_mode else "普通模式"
        for event in self._graph.stream(
            payload,
            config=self._run_config(plan_mode=plan_mode),
            stream_mode="values",
        ):
            result = event
            for message in event.get("messages", []):
                message_id = message.id or str(id(message))
                if message_id in seen_message_ids:
                    continue
                seen_message_ids.add(message_id)
                mode = _execution_mode(message, mode)
                if progress_callback is not None:
                    for progress in _progress_events(message, mode):
                        progress_callback(progress)
        return result

    def stream(self, message: str, trace_sink: Callable[[dict[str, Any]], None] | None = None,
               progress_callback: Callable[[dict[str, Any]], None] | None = None) -> Iterator[str]:
        """流式运行 Agent，在每次状态更新出现 AI 文本时向调用方产出内容。"""
        # 与 invoke 保持相同的输入校验，防止两种接口行为不一致。
        if not message.strip():
            raise ValueError("message 不能为空")
        message = str(check_query(message))
        command_result = self._run_special_command(message)
        if command_result is not None:
            yield command_result
            return
        plan_task = plan_command_task(message)
        plan_mode = plan_task is not None
        if plan_task is not None:
            message = plan_task
        if self._sandbox is not None and hasattr(self._sandbox, "begin_task"):
            self._sandbox.begin_task(message, f"{self.thread_id}-{uuid4().hex}")
        # stream 返回图执行过程中的多个状态快照，而不是只返回最终状态。
        completed = False
        user_message_id = f"usr_{uuid4().hex}"
        if self._approval_provider is not None:
            self._approval_provider.begin_request()
        try:
            with self._event_dispatcher.bind(progress_callback):
                yield from self._stream_messages(message, user_message_id, plan_mode=plan_mode)
            completed = True
        finally:
            if self._approval_provider is not None:
                self._approval_provider.end_request()
            if self._sandbox is not None and hasattr(self._sandbox, "finish_task"):
                task_result = self._sandbox.finish_task(success=completed)
                if completed and task_result is not None and task_result["status"] != "ok":
                    raise RuntimeError(f"任务提交失败：{task_result['reason']}")
        self._finish_trace(message, _last_text(self._conversation_messages), self._conversation_messages,
                           user_message_id, trace_sink)
        if self._conversation_database is not None:
            self._conversation_database.record_completed_turn(message, _last_text(self._conversation_messages))
        # 只有流被完整消费后才视为本轮成功结束，提前取消时不触发记忆生成。
        if completed and self._memory_scheduler is not None:
            self._memory_scheduler.notify()

    def _stream_messages(self, message: str, user_message_id: str, *, plan_mode: bool = False) -> Iterator[str]:
        for event in self._graph.stream(
            # 每次用户输入都有独立 ID，以支持数据库去重与来源追踪。
            {"messages": [HumanMessage(content=message, id=user_message_id)]},
            # 复用当前引擎的线程 ID，从而保留已有多轮上下文。
            config=self._run_config(plan_mode=plan_mode),
            # values 模式返回每一步合并后的完整状态，便于直接读取 messages。
            stream_mode="values",
        ):
            # 某些中间状态可能没有 messages，因此提供空列表作为安全默认值。
            messages = event.get("messages", [])
            self._conversation_messages = list(messages)
            # 只处理最后一条为 AIMessage 的状态，忽略用户消息和工具结果状态。
            if messages and isinstance(messages[-1], AIMessage):
                # 将字符串或内容块形式的 AIMessage 统一转换为纯文本。
                text = _message_text(messages[-1])
                # 不向调用方产出空字符串，避免制造没有内容的流事件。
                if text:
                    yield text

    def _finish_trace(
        self,
        prompt: str,
        answer: str,
        messages: list[BaseMessage],
        user_message_id: str,
        trace_sink: Callable[[dict[str, Any]], None] | None,
    ) -> None:
        if not self._record_trace:
            return
        trace = {
            "mode": "normal",
            "workspace": str(self._project_root) if self._project_root is not None else None,
            "thread_id": self.thread_id,
            "prompt": prompt,
            "answer": answer,
            "messages": trace_messages(messages, user_message_id),
        }
        if trace_sink is not None:
            trace_sink(trace)
        else:
            submit_trace(trace).add_done_callback(log_trace_failure)

    def _run_config(self, *, plan_mode: bool = False) -> dict[str, Any]:
        """构造 LangGraph 每次运行所需的可配置线程参数。"""
        # configurable.thread_id 是 LangGraph checkpointer 识别会话的标准位置。
        configurable: dict[str, Any] = {"thread_id": self.thread_id}
        if plan_mode:
            configurable["cdex_plan_mode"] = True
        return {"configurable": configurable}


def create_agent_engine(
    # 已构造的配置优先；传入后不会再次从磁盘或环境变量加载配置。
    config: AgentConfig | None = None,
    # 星号之后的参数只能按名称传递，避免多个路径和回调参数被传错位置。
    *,
    # 未传 config 时，从该项目根目录加载 .codex.json 等配置。
    project_root: str | Path | None = None,
    # 调用方提供的业务工具会追加到 cdex 默认工具之后。
    tools: Sequence[BaseTool] = (),
    # 可选向量化函数；未提供时 semantic_search 会返回 vector_unavailable。
    embedder: Embedder | None = None,
    # 可替换 DeepSeek 搜索传输层，主要用于代理、自定义网络栈和单元测试。
    search_transport: Transport | None = None,
    # 可覆盖基础提示词目录；默认读取 ~/.cdex/prompts。
    prompt_root: str | Path | None = None,
    # 默认加载长期记忆路由提示词；传 None 可显式关闭。
    memory_prompt_path: str | Path | None = DEFAULT_MEMORY_PROMPT,
    # LLM 输入输出的默认持久化位置，可在测试或多实例部署时覆盖。
    conversation_database_path: str | Path = DEFAULT_DATABASE_PATH,
    memory_scheduler: MemoryScheduler | None = None,
    record_conversation: bool = True,
    review_mode: bool = False,
    response_format: type | None = None,
    approval_provider: ApprovalProvider | None = None,
) -> AgentEngine:
    """装配模型、提示词、工具、记忆中间件和文件后端，返回可用 Agent。"""
    # 引擎启动时确保 workspace 存在标准项目配置模板；显式 AgentConfig 仍优先。
    config_root = config.project_root if config is not None else Path(project_root or Path.cwd()).resolve()
    if not review_mode:
        ensure_project_config(config_root)
    settings = config or load_config(config_root)
    model = create_chat_model(settings.model)
    # 固定沙箱目录作为唯一共享目录挂载到 /shared；避免容器直接读写整个项目目录。
    provider: ApprovalProvider | None = None
    if review_mode:
        backend = ReviewFilesystemBackend(settings.project_root)
        agent_backend = backend
        skill_sources = None
        skill_backend = None
        mcp_manager = None
        mcp_tools = ()
        mcp_warnings = ()
    else:
        try:
            provider = approval_provider or DenyApprovalProvider()
            # 使用兼容名称调用项目后端，便于旧集成继续替换该实现。
            backend = ProjectDockerBackend(
                project_root=settings.project_root,
                approval_provider=provider,
                auto_approve_workspace_edits=settings.approval.auto_approve_workspace_edits,
            )
        except (DockerError, WslSandboxError) as error:
            raise ConfigurationError(f"沙箱启动失败: {error}") from error
        USER_SKILLS_ROOT.mkdir(parents=True, exist_ok=True)
        RSI_SKILLS_ROOT.mkdir(parents=True, exist_ok=True)
        skill_sources = ["/__cdex_system_skills/", "/__cdex_rsi_skills/", "/__cdex_user_skills/"]
        skill_roots = (SYSTEM_SKILLS_ROOT, RSI_SKILLS_ROOT, USER_SKILLS_ROOT)
        agent_backend = CompositeBackend(default=backend, routes={
            source: SkillIndexBackend(root) for source, root in zip(skill_sources, skill_roots)
        })
        skill_backend = CompositeBackend(default=backend, routes={
            source: ReviewFilesystemBackend(root) for source, root in zip(skill_sources, skill_roots)
        })
        mcp_manager = MCPManager(settings.mcp)
        mcp_startup = mcp_manager.start()
        mcp_tools = mcp_startup.tools
        mcp_warnings = mcp_startup.warnings
    # 将可选单一路径转换为加载器接受的路径序列；None 表示完全禁用记忆提示词。
    if review_mode:
        system_prompt = "你是独立审核 Agent。只能读取工作区文件并审核主 Agent 的结果，不得修改文件或执行任务。"
    else:
        memory_paths = (memory_prompt_path,) if memory_prompt_path is not None else ()
        # 按 system、user、memory 的顺序递归发现并拼装全部 Markdown 提示词。
        prompt_bundle = PromptLoader(prompt_root, memory_paths=memory_paths).load()
        # PromptBundle 已按 system → 用户安全边界 → user → memory 排序，可直接作为系统提示词主体。
        system_prompt = prompt_bundle.system_prompt
    # 项目配置中的附加提示词最后加入，但不会替代基础安全提示词。
    #用户额外提供的提示词，可能为空
    if settings.system_prompt and not review_mode:
        # 注释边界便于调试时识别该内容来自项目配置而非内置资源。
        system_prompt = (
            f"{system_prompt}\n\n"
            f"<!-- prompt:workspace:security-boundary -->\n"
            f"{WORKSPACE_PROMPT_BOUNDARY}\n\n"
            f"<!-- prompt:workspace:config -->\n"
            f"{settings.system_prompt}\n\n"
            f"<!-- prompt:workspace:security-boundary-end -->\n"
            f"{WORKSPACE_PROMPT_END_BOUNDARY}"
        )
    # 在编译图之前创建线程 ID，使数据库 session_id 与 LangGraph thread_id 对齐。
    thread_id = uuid4().hex
    # 中间件会记录每次送入 LLM 的 user/tool 文本和 LLM 生成的 assistant 文本。
    conversation_database = (
        ConversationDatabase(conversation_database_path, session_id=f"ses_cdex_{thread_id}")
        if record_conversation and not review_mode else None
    )
    recording_middleware = (
        ConversationRecordingMiddleware(conversation_database)
        if conversation_database is not None else None
    )
    compression_middleware = None if review_mode else AsyncContextCompressionMiddleware(
        model,
        settings.context_compression,
    )
    code_completion_middleware = CodeToolCompletionMiddleware() if not review_mode else None
    workspace_context_middleware = DynamicWorkspaceContextMiddleware(settings.project_root) if not review_mode else None
    runtime_context_middleware = DynamicRuntimeContextMiddleware(settings.project_root) if not review_mode else None
    # 每轮完整回答后尝试启动独立记忆进程，已有任务运行时跳过。
    scheduler = (memory_scheduler or MemoryScheduler()) if record_conversation and not review_mode else None
    event_dispatcher = EventDispatcher()
    approval_middleware = ApprovalMiddleware(provider) if provider is not None else None
    if provider is not None:
        provider.set_event_sink(event_dispatcher.emit)
    # 将所有组件编译成具备 Think → Act → Observe 循环的可执行状态图。
    try:
        # registry 统一创建默认工具、code_tool、调用方工具、MCP 工具和 subagent。
        agent_tools = [] if review_mode else build_agent_tools(
            settings,
            model=model,
            backend=agent_backend,
            event_dispatcher=event_dispatcher,
            skill_backend=skill_backend,
            skill_roots=skill_roots,
            skill_sources=skill_sources,
            embedder=embedder,
            search_transport=search_transport,
            additional_tools=tools,
            mcp_tools=mcp_tools,
            approval_middleware=approval_middleware,
        )
        #创建主agent
        graph = create_deep_agent(
        # 主模型负责推理、选择工具并生成最终回复。
        model=model,
        # Deep Agents 自带文件、grep、glob、execute；此处只注册额外和外部工具。
        tools=list(agent_tools),
        skills=None,
        response_format=response_format,
        # 系统提示词包含基础安全约束、产品规范、场景规则和记忆路由。
        system_prompt=system_prompt,
        # 模型记录中间件包裹每一次模型调用，但不改变请求和响应内容。
        middleware=[] if review_mode else [
            SkillsMiddleware(
                backend=agent_backend,
                sources=skill_sources,
                system_prompt=(
                    "可用技能目录：\n{skills_locations}\n"
                    "技能加载提示：\n{skills_load_warnings}\n"
                    "可用技能：\n{skills_list}\n"
                    "需要使用技能时，按名称调用 run_skill(skill_name, task)。"
                    "不要读取或检索技能目录中的 SKILL.md 正文。"
                ),
            ),
            runtime_context_middleware,
            *([approval_middleware] if approval_middleware is not None else []),
            workspace_context_middleware,
            code_completion_middleware,
            compression_middleware,
            *([recording_middleware] if recording_middleware is not None else []),
        ],
        # 后端决定 Agent 内置文件工具能访问的文件范围和路径语义。
        backend=agent_backend,
        # 保存当前进程内的线程消息状态，以支持连续调用 invoke/stream。
        checkpointer=None if review_mode else InMemorySaver(),
        # 调试开关来自配置，开启时由 LangGraph 输出更详细的执行信息。
        debug=settings.debug,
        # 固定名称用于追踪、日志和 LangSmith 等外部可观测系统识别 Agent。
            name="cdex-agent",
        )
    except Exception:
        if compression_middleware is not None:
            compression_middleware.close()
        if mcp_manager is not None:
            mcp_manager.close()
        if not review_mode:
            backend.close()
        raise
    # 包装编译图，并复用创建中间件时使用的同一个线程 ID。
    return AgentEngine(
        graph,
        thread_id=thread_id,
        memory_scheduler=scheduler,
        conversation_database=conversation_database,
        startup_warnings=mcp_warnings,
        mcp_manager=mcp_manager,
        sandbox=backend if not review_mode else None,
        compression_middleware=compression_middleware,
        event_dispatcher=event_dispatcher,
        record_trace=record_conversation and not review_mode,
        project_root=settings.project_root,
        approval_provider=provider,
    )


def plan_command_task(message: str) -> str | None:
    """返回 /plan 的任务文本，空字符串表示缺少任务。"""
    parts = message.split(maxsplit=1)
    if not parts or parts[0] != "/plan":
        return None
    return parts[1].strip() if len(parts) > 1 else ""


def _human_message_count(messages: Sequence[BaseMessage]) -> int:
    """统计消息状态中的用户轮数。"""
    return sum(isinstance(message, HumanMessage) for message in messages)


def _last_text(messages: Sequence[BaseMessage]) -> str:
    """从完整消息历史中找到并返回最后一条 AI 文本。"""
    # 逆序扫描可在通常情况下第一步就命中最终回答，避免遍历全部历史。
    for message in reversed(messages):
        # 工具消息和用户消息都不是 Agent 的最终自然语言回答，因此跳过。
        if isinstance(message, AIMessage):
            # 统一处理 AIMessage 的字符串内容和结构化文本块内容。
            return _message_text(message)
    # 没有 AIMessage 表示图没有按预期产出模型回复，应向调用方暴露异常。
    raise RuntimeError("Agent 未返回文本消息")


def _execution_mode(message: BaseMessage, current: str = "普通模式") -> str:
    """从 Agent 协议标记和 subagent 调用中识别执行模式。"""
    if not isinstance(message, AIMessage):
        return current
    text = _message_text(message)
    if "[plan模式]" in text or any(
        tool_call.get("name") == "subagent" for tool_call in message.tool_calls
    ):
        return "plan模式"
    return current


def _progress_events(message: BaseMessage, mode: str) -> list[dict[str, Any]]:
    """实现 progress_events 对应的内部处理逻辑。"""
    if isinstance(message, AIMessage):
        text = _message_text(message).replace("[plan模式]", "").replace("[普通模式]", "").strip()
        if message.tool_calls:
            events = []
            for tool_call in message.tool_calls:
                tool_name = str(tool_call.get("name", "unknown"))
                events.append({
                    "type": "tool_start",
                    "mode": mode,
                    "tool": tool_name,
                })
            return events
        if text:
            return [{"type": "agent", "mode": mode, "text": text}]
    elif isinstance(message, ToolMessage):
        tool_name = message.name or "unknown"
        failed = getattr(message, "status", None) == "error"
        return [{
            "type": "tool_end",
            "mode": mode,
            "tool": tool_name,
            "status": "failed" if failed else "success",
        }]
    return []


def _message_text(message: AIMessage) -> str:
    """使用 LangChain 标准消息接口提取纯文本。"""
    return str(message.text).strip()

