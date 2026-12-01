"""实现 cdex 的 files_manager/__init__.py 模块职责，并保持其对外接口集中可测试。"""

from cdex.files_manager.document_parser import parse_document

__all__ = ["parse_document"]
