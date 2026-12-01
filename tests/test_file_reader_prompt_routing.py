from cdex.config import FileReadConfig
from cdex.tools.file_reader import create_query_read_file_tool


class FakeModel:
    pass


def test_query_read_file_description_routes_paper_questions(tmp_path):
    tool = create_query_read_file_tool(tmp_path, FileReadConfig(), FakeModel())
    description = tool.description

    assert "论文、PDF、DOCX 和长文档" in description
    assert "核心结论" in description
    assert "不得只" in description
    assert "论文.pdf" in description
    assert "file_tokens`` 可以省略" in description
