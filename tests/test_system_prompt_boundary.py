from cdex.prompts import PromptLoader
from cdex.prompts.loader import SYSTEM_PROMPT_BOUNDARY, USER_PROMPT_SAFETY_BOUNDARY


def test_system_prompt_boundary_precedes_user_boundary_and_user_content(tmp_path):
    (tmp_path / "system").mkdir()
    (tmp_path / "user").mkdir()
    (tmp_path / "system" / "agent.md").write_text("system rule", encoding="utf-8")
    (tmp_path / "user" / "custom.md").write_text("user preference", encoding="utf-8")

    prompt = PromptLoader(tmp_path).load().system_prompt

    assert prompt.index(SYSTEM_PROMPT_BOUNDARY) < prompt.index("system rule")
    assert prompt.index("system rule") < prompt.index(USER_PROMPT_SAFETY_BOUNDARY)
    assert prompt.index(USER_PROMPT_SAFETY_BOUNDARY) < prompt.index("user preference")
