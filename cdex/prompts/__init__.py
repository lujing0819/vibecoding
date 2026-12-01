"""实现 cdex 的 prompts/__init__.py 模块职责，并保持其对外接口集中可测试。"""

from cdex.prompts.loader import PromptLoader
from cdex.prompts.models import PromptBundle, PromptDocument

__all__ = [
    "PromptBundle",
    "PromptDocument",
    "PromptLoader",
]

