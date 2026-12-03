from cdex.memory.generate_test_dialogues import DialogueBatch, DialoguePair, build_records
from cdex.memory.merge_memory_graph import CandidateGroups, MergeDecision, candidate_groups, compare_group


class FakeModel:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.schemas = []

    def with_structured_output(self, schema):
        self.schemas.append(schema)
        return self

    def invoke(self, prompt):
        return next(self.responses)


def test_dialogue_generation_uses_structured_batch():
    model = FakeModel([DialogueBatch(dialogues=[DialoguePair(user="偏好中文", assistant="好的")])])
    records = build_records(2, 1, model, "test")

    assert model.schemas == [DialogueBatch]
    assert [record["role"] for record in records] == ["user", "assistant"]
    assert [record["text"] for record in records] == ["偏好中文", "好的"]


def test_wiki_merge_uses_structured_decisions(tmp_path):
    first = tmp_path / "a.md"
    second = tmp_path / "b.md"
    first.write_text("A", encoding="utf-8")
    second.write_text("B", encoding="utf-8")
    paths = {"a.md": first, "b.md": second}
    model = FakeModel([
        CandidateGroups(groups=[["a.md", "b.md"]]),
        MergeDecision(merge=False, reason="主题不同"),
    ])

    groups = candidate_groups(model, "test", "", list(paths))
    decision = compare_group(model, "test", groups[0], paths)

    assert groups == [["a.md", "b.md"]]
    assert decision["merge"] is False
    assert decision["reason"] == "主题不同"
    assert model.schemas == [CandidateGroups, MergeDecision]
