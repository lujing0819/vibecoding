"""实现 cdex 的 context/__init__.py 模块职责，并保持其对外接口集中可测试。"""

from cdex.context.compression import AsyncContextCompressionMiddleware
from cdex.context.code_completion import CodeToolCompletionMiddleware
from cdex.context.workspace_context import DynamicWorkspaceContextMiddleware
from cdex.context.approval import ApprovalMiddleware
from cdex.context.runtime_context import DynamicRuntimeContextMiddleware

__all__ = [
    "AsyncContextCompressionMiddleware",
    "CodeToolCompletionMiddleware",
    "DynamicWorkspaceContextMiddleware",
    "ApprovalMiddleware",
    "DynamicRuntimeContextMiddleware",
]
