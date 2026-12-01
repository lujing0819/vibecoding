from cdex.prompts import PromptLoader
from cdex.prompts.loader import (
    SYSTEM_PROMPT_BOUNDARY,
    USER_PROMPT_END_BOUNDARY,
    USER_PROMPT_SAFETY_BOUNDARY,
    WORKSPACE_PROMPT_BOUNDARY,
)


def write(path, content):
    path.write_text(content, encoding="utf-8")


def test_prompts_are_assembled_in_trust_order(tmp_path):
    (tmp_path / "system").mkdir()
    (tmp_path / "user").mkdir()
    write(tmp_path / "system" / "agent.md", "system agent")
    write(tmp_path / "system" / "product.md", "system product")
    write(tmp_path / "system" / "rules.md", "system rules")
    write(tmp_path / "user" / "preference.md", "user preference")
    memory = tmp_path / "memory.md"
    write(memory, "memory routing")

    bundle = PromptLoader(tmp_path, memory_paths=(memory,)).load()

    assert [document.source for document in bundle.loaded] == [
        "system", "system", "system", "user", "memory"
    ]
    assert bundle.system_prompt.index("system agent") < bundle.system_prompt.index("system product")
    assert bundle.system_prompt.index(SYSTEM_PROMPT_BOUNDARY) < bundle.system_prompt.index("system agent")
    assert bundle.system_prompt.index("system rules") < bundle.system_prompt.index(USER_PROMPT_SAFETY_BOUNDARY)
    assert bundle.system_prompt.index(USER_PROMPT_SAFETY_BOUNDARY) < bundle.system_prompt.index("user preference")
    assert bundle.system_prompt.index("user preference") < bundle.system_prompt.index(USER_PROMPT_END_BOUNDARY)
    assert bundle.system_prompt.index(USER_PROMPT_END_BOUNDARY) < bundle.system_prompt.index("memory routing")


def test_markdown_is_loaded_as_plain_text_without_yaml_parsing(tmp_path):
    (tmp_path / "system").mkdir()
    (tmp_path / "user").mkdir()
    content = "---\nnot: valid: yaml\n---\nplain content"
    write(tmp_path / "system" / "plain.md", content)

    bundle = PromptLoader(tmp_path).load()

    assert bundle.loaded[0].content == content
    assert content in bundle.system_prompt


def test_user_prompts_are_loaded_recursively(tmp_path):
    (tmp_path / "system").mkdir()
    nested = tmp_path / "user" / "team"
    nested.mkdir(parents=True)
    write(nested / "rules.md", "team rules")

    bundle = PromptLoader(tmp_path).load()

    assert [document.name for document in bundle.loaded] == ["rules"]
    assert USER_PROMPT_SAFETY_BOUNDARY in bundle.system_prompt


def test_no_user_prompt_means_no_user_boundary(tmp_path):
    (tmp_path / "system").mkdir()
    (tmp_path / "user").mkdir()
    write(tmp_path / "system" / "rules.md", "system only")

    bundle = PromptLoader(tmp_path).load()

    assert USER_PROMPT_SAFETY_BOUNDARY not in bundle.system_prompt


def test_external_memory_prompt_loads_last(tmp_path):
    prompt_root = tmp_path / "prompts"
    (prompt_root / "system").mkdir(parents=True)
    (prompt_root / "user").mkdir()
    write(prompt_root / "system" / "agent.md", "agent")
    memory_prompt = tmp_path / "memory" / "memory_prompt.md"
    memory_prompt.parent.mkdir()
    write(memory_prompt, "memory routing")

    bundle = PromptLoader(prompt_root, memory_paths=(memory_prompt,)).load()

    assert bundle.loaded[-1].source == "memory"
    assert bundle.loaded[-1].path == memory_prompt.resolve()
    assert bundle.system_prompt.endswith("memory routing")


def test_plan_prompt_is_always_loaded():
    bundle = PromptLoader().load()

    assert any(document.name == "plan" for document in bundle.loaded)
    assert "planning -> executing -> verifying -> completed" in bundle.system_prompt


def test_base_prompt_defines_strict_sandbox_boundary():
    bundle = PromptLoader().load()

    assert "文件工具只能使用项目相对路径" in bundle.system_prompt
    assert "不要向沙箱传入目录、项目快照、无关文件" in bundle.system_prompt
