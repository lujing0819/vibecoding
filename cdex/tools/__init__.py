"""实现 cdex 的 tools/__init__.py 模块职责，并保持其对外接口集中可测试。"""

from cdex.tools.registry import build_agent_tools

__all__ = ["build_agent_tools"]

