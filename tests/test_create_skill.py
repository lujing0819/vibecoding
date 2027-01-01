import json
from types import SimpleNamespace

from cdex import create_skill
from cdex.create_skill import SkillDecision, _skill_name, create_skills, extract_workflow


def sample_trace(mode="normal", status="passed"):
    attempt = {"prompt": "分析 C:\\private\\notes.txt 中的流程", "messages": [
        {"type": "ai", "tool_calls": [{"id": "1", "name": "glob", "args": {"pattern": "*.md"}}]},
        {"type": "tool", "tool_call_id": "1", "content": "绝密文档内容不得沉淀"},
        {"type": "ai", "tool_calls": [{"id": "2", "name": "read_file", "args": {"file_path": "a.md"}}]},
        {"type": "tool", "tool_call_id": "2", "content": "更多文档事实"},
        {"type": "ai", "tool_calls": [{"id": "3", "name": "execute", "args": {"command": "pytest"}}]},
        {"type": "tool", "tool_call_id": "3", "content": "tests passed"},
    ]}
    if mode == "goal":
        return {"mode": mode, "status": status, "attempts": [attempt], "events": [
            {"type": "goal_result", "passed": False, "feedback": "私人审核意见"},
            {"type": "goal_finished", "status": status},
        ]}
    return {"mode": mode, **attempt}


def decision(name="inspect-then-verify"):
    return SkillDecision(worthwhile=True, reason="可复用", name=name,
                         description="定位文件并验证修改", steps=[
                             "先用 glob 查找候选文件，再用 read_file 确认目标。",
                             "修改后调用 execute 运行针对性测试。",
                         ], pitfalls=["文件匹配不唯一时先核对内容。"],
                         verification=["确认 execute 测试通过。"])


def test_extract_workflow_excludes_tool_output_and_private_paths():
    workflow = extract_workflow(sample_trace())

    assert [item["tool"] for item in workflow["tool_sequence"] if "tool" in item] == [
        "glob", "read_file", "execute",
    ]
    serialized = json.dumps(workflow, ensure_ascii=False)
    assert "绝密文档内容" not in serialized
    assert "私人" not in serialized
    assert "C:\\private" not in serialized


def test_goal_requires_success_and_keeps_retry_signal():
    assert extract_workflow(sample_trace("goal", "exhausted")) is None
    assert extract_workflow(sample_trace("goal"))["rejected_attempts"] == 1


def test_create_skills_writes_once_and_never_sends_document_content(tmp_path):
    trace_root = tmp_path / "traces"
    output_root = tmp_path / "skills"
    trace_root.mkdir()
    (trace_root / "one.json").write_text(json.dumps(sample_trace(), ensure_ascii=False), encoding="utf-8")

    class Reviewer:
        def __init__(self):
            self.prompts = []

        def invoke(self, prompt):
            self.prompts.append(prompt)
            return decision()

    reviewer = Reviewer()
    assert create_skills(trace_root, output_root, reviewer) == {"created": 1, "skipped": 0, "failed": 0}
    skill = output_root / "inspect-then-verify" / "SKILL.md"
    assert skill.is_file()
    assert "glob" in skill.read_text(encoding="utf-8")
    assert "绝密文档内容" not in reviewer.prompts[0]
    assert "更多文档事实" not in reviewer.prompts[0]
    assert create_skills(trace_root, output_root, reviewer) == {"created": 0, "skipped": 0, "failed": 0}
    assert len(reviewer.prompts) == 1


def test_dry_run_does_not_write_and_rejects_private_generated_content(tmp_path):
    trace_root = tmp_path / "traces"
    output_root = tmp_path / "skills"
    trace_root.mkdir()
    (trace_root / "one.json").write_text(json.dumps(sample_trace()), encoding="utf-8")

    class Reviewer:
        def invoke(self, prompt):
            return decision()

    assert create_skills(trace_root, output_root, Reviewer(), dry_run=True)["created"] == 1
    assert not output_root.exists()

    class UnsafeReviewer:
        def invoke(self, prompt):
            result = decision()
            result.steps[0] = "read_file C:\\private\\notes.txt"
            return result

    assert create_skills(trace_root, output_root, UnsafeReviewer())["skipped"] == 1
    assert not (output_root / "inspect-then-verify").exists()


def test_chinese_skill_name_uses_stable_tool_based_directory(tmp_path):
    trace_root = tmp_path / "traces"
    trace_root.mkdir()
    (trace_root / "one.json").write_text(json.dumps(sample_trace(), ensure_ascii=False), encoding="utf-8")
    output_root = tmp_path / "skills"

    class Reviewer:
        def invoke(self, prompt):
            return decision("规范驱动的内容生成与执行校验循环")

    assert create_skills(trace_root, output_root, Reviewer())["created"] == 1
    skill = next(output_root.glob("*/SKILL.md"))
    assert skill.parent.name.startswith("workflow-glob-read-file-execute-")
    assert f"name: {skill.parent.name}" in skill.read_text(encoding="utf-8")
    assert create_skills(trace_root, output_root, Reviewer())["created"] == 0


def test_skill_name_normalizes_english_and_is_stable_for_chinese():
    workflow = extract_workflow(sample_trace())

    assert _skill_name("Inspect_Files & Verify", workflow) == "inspect-files-verify"
    assert _skill_name("中文名称", workflow) == _skill_name("其他中文名称", workflow)


def test_bad_trace_does_not_stop_later_traces(tmp_path):
    trace_root = tmp_path / "traces"
    trace_root.mkdir()
    (trace_root / "bad.json").write_text("{bad", encoding="utf-8")
    (trace_root / "good.json").write_text(json.dumps(sample_trace()), encoding="utf-8")

    class Reviewer:
        def invoke(self, prompt):
            return decision()

    assert create_skills(trace_root, tmp_path / "skills", Reviewer()) == {
        "created": 1, "skipped": 0, "failed": 1,
    }


def test_main_uses_fixed_directories(tmp_path, monkeypatch):
    trace_root = tmp_path / "trace"
    trace_root.mkdir()
    output_root = tmp_path / "rsi_skills"
    monkeypatch.setattr(create_skill, "TRACE_ROOT", trace_root)
    monkeypatch.setattr(create_skill, "RSI_SKILLS_ROOT", output_root)
    monkeypatch.setattr(create_skill, "load_config", lambda: SimpleNamespace(model=SimpleNamespace(
        model_name="test", api_key="key", base_url="https://example.test",
    )))

    class Model:
        def with_structured_output(self, schema):
            assert schema is SkillDecision
            return self

    monkeypatch.setattr(create_skill, "create_skill_review_model", lambda config: Model())
    calls = []
    monkeypatch.setattr(create_skill, "create_skills", lambda *args: calls.append(args) or {
        "created": 0, "skipped": 0, "failed": 0,
    })

    assert create_skill.main() == 0
    assert len(calls) == 1
    assert calls[0][0:2] == (trace_root, output_root)
