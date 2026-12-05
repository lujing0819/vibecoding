"""集中创建并注册 cdex 默认业务工具。"""

from __future__ import annotations

# Sequence 表示调用方只依赖有序工具集合，不要求返回值必须是可变 list。
from collections.abc import Sequence
from pathlib import Path

# BaseTool 是所有 LangChain 工具的共同基类，作为注册表的统一返回类型。
from langchain_core.tools import BaseTool
# OpenAIEmbeddings 连接百炼的 OpenAI 兼容 embedding 接口，为大文件 RAG 建索引。
from langchain_openai import OpenAIEmbeddings

# AgentConfig 集中提供项目根目录、模型、搜索、文件读取和 rerank 配置。
from cdex.config import AgentConfig
from cdex.events import EventDispatcher
# code_tool 依赖 Docker backend，但仍由统一注册表创建。
from cdex.tools.code_tool import create_code_tool
# 文件读取工具按 token 数在全文、摘要和 RAG 三种策略间切换。
from cdex.tools.file_reader import BailianReranker, create_query_read_file_tool
# LSP 工具集合提供定义跳转、引用查找和调用层次能力。
from cdex.tools.lsp import create_lsp_tools
# 本地执行工具仅运行静态分析确认没有宿主机副作用的 Python。
from cdex.tools.local_execute import create_local_execute_tool
# 长期记忆必须通过独立只读工具访问，不能复用工作区 read_file。
from cdex.tools.memory_reader import create_memory_read_tool
# 语义检索工具使用调用方可选注入的 embedding 函数检索工作区文本。
from cdex.tools.semantic_search import Embedder, SemanticSearchService, create_semantic_search_tool
from cdex.tools.skill_installer import create_skill_installer_tools
# subagent 最后创建，并继承注册表中除 subagent 自身外的全部工具。
from cdex.tools.run_skill import create_run_skill_tool
from cdex.tools.subagent import create_subagent_tool
# Web 搜索工具支持替换 HTTP 传输层，便于测试和自定义网络环境。
from cdex.tools.web_search import DeepSeekSearchClient, Transport, create_web_search_tool


# Deep Agents 创建图时会根据 backend 自动提供这些基础工具。
# 注册表不重复创建它们，该常量用于文档、测试和未来的工具重名校验。
DEEPAGENTS_BUILTIN_TOOLS: tuple[str, ...] = (
    # 列出项目目录内容。
    "ls",
    # 读取项目文件。
    "read_file",
    # 创建或覆盖项目文件。
    "write_file",
    # 对项目文件执行精确字符串替换。
    "edit_file",
    # 按文件名模式搜索项目文件。
    "glob",
    # 在项目文本中执行全文检索。
    "grep",
    # 通过 ProjectDockerBackend 在 Docker 沙箱执行命令。
    "execute",
)


def build_agent_tools(
    config: AgentConfig,
    *,
    model: object,
    backend: object,
    event_dispatcher: EventDispatcher | None = None,
    skill_backend: object | None = None,
    skill_roots: Sequence[Path] = (),
    skill_sources: Sequence[str] = (),
    embedder: Embedder | None = None,
    search_transport: Transport | None = None,
    additional_tools: Sequence[BaseTool] = (),
    mcp_tools: Sequence[BaseTool] = (),
    approval_middleware: object | None = None,
) -> Sequence[BaseTool]:
    """创建并返回主 Agent 使用的全部非内置工具。

    Args:
        config: 已完成校验的 Agent 配置，提供项目路径和外部服务参数。
        model: 主聊天模型；中型文件摘要和 RAG 最终总结会复用它。
        backend: 项目文件与 Docker backend，供 code_tool 和 subagent 使用。
        embedder: 可选的工作区语义检索向量函数；未提供时工具明确降级。
        search_transport: 可替换的 DeepSeek 搜索 HTTP 传输实现。
        additional_tools: 调用方额外注入的业务工具。
        mcp_tools: MCPManager 启动后发现的动态工具。

    Returns:
        按稳定顺序排列的完整 LangChain 工具序列，可直接传给
        ``create_deep_agent(tools=...)``。
    """
    # 先创建 DeepSeek 搜索客户端，再把它包装成模型可调用的 web_search 工具。
    web_search = create_web_search_tool(
        DeepSeekSearchClient(config.search, transport=search_transport)
    )
    # 语义检索服务绑定当前 workspace；索引和路径边界都以 project_root 为准。
    semantic_search = create_semantic_search_tool(
        SemanticSearchService(config.project_root, embedder=embedder)
    )
    # 大文件读取使用百炼 embedding。chunk_size=20 遵守接口单批最多 20 条限制。
    embeddings = OpenAIEmbeddings(
        # embedding 模型名称来自 ~/.cdex/.env 中的 BAILIAN_EMBEDDING_MODEL。
        model=config.model.embedding_model,
        # 百炼聊天、embedding 和 rerank 共用同一个 API Key。
        api_key=config.model.api_key,
        # 使用与聊天模型一致的 OpenAI 兼容服务根地址。
        base_url=config.model.base_url,
        # 百炼接口限制单批文本数不超过 20，显式配置可避免 400 错误。
        chunk_size=20,
        # 不使用 OpenAI 模型名推断上下文长度，避免第三方模型 tokenizer 不兼容。
        check_embedding_ctx_length=False,
    )
    # 初步向量召回后，通过百炼 rerank 模型提高与用户 query 的相关性排序。
    reranker = BailianReranker(
        api_key=config.model.api_key,
        model=config.model.rerank_model,
        base_url=config.model.rerank_base_url,
    )
    # query_read_file 同时注入 workspace、阈值、LLM、embedding 和 reranker。
    query_read_file = create_query_read_file_tool(
        # 限制文件读取范围为当前项目。
        config.project_root,
        # 控制直接读取、中型摘要和大文件 RAG 的 token 阈值。
        config.file_read,
        # 用于中型文件摘要及 RAG 片段最终回答。
        model,
        # 用于建立和加载持久化向量索引。
        embeddings=embeddings,
        # 写入索引元数据；模型变化时触发索引重建。
        embedding_model=config.model.embedding_model,
        # 对向量召回候选进行二次重排。
        reranker=reranker,
    )
    # LSP 服务同样限制在当前项目根目录，返回一组独立工具。
    lsp_tools = create_lsp_tools(config.project_root)
    # memory_read 的根目录固定为 ~/.cdex/memory，不接受 workspace 路径。
    memory_read = create_memory_read_tool()
    # local_execute 绑定 workspace，执行前会静态检查 Python 是否可能修改宿主机。
    local_execute = create_local_execute_tool(config.project_root)
    # code_tool 接收主 Agent 生成的代码，写入 workspace 后用 Docker backend 验证。
    code_tool = create_code_tool(backend)
    # shared_tools 是主 Agent 与 subagent 共享的集合，其中故意不包含 subagent 自身。
    shared_tools = [
        web_search,
        semantic_search,
        query_read_file,
        memory_read,
        local_execute,
        *lsp_tools,
        code_tool,
        *additional_tools,
        *mcp_tools,
        *create_skill_installer_tools(),
    ]
    # subagent 使用相同模型/backend/工具，但无法递归创建另一个 subagent。
    nested_middleware = (approval_middleware,) if approval_middleware is not None else ()
    subagent = create_subagent_tool(
        model, backend, tools=shared_tools, event_dispatcher=event_dispatcher,
        middleware=nested_middleware,
    )
    run_skill = create_run_skill_tool(
        model, skill_backend or backend, skill_roots=skill_roots,
        skill_sources=skill_sources, tools=shared_tools, event_dispatcher=event_dispatcher,
        middleware=nested_middleware,
    )
    # 返回顺序保持稳定，主 Agent可直接使用，无需在 engine.py 识别具体工具。
    return [*shared_tools, subagent, run_skill]

