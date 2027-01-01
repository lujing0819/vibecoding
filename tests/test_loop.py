import threading
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

import cdex.loop as loop_module
from cdex.loop import GoalTask, PlanTask, RequestClassification, ScheduledTask, StopTask, TaskLoop, parse_request


class FakeModel:
    def __init__(self, content):
        self.content = content
        self.messages = None
        self.schema = None

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, messages):
        self.messages = messages
        return self.schema.model_validate(json.loads(self.content))


def test_parse_recurring_request():
    model = FakeModel('{"scheduled":true,"interval_seconds":60,"task":"检查项目状态"}')

    assert parse_request("每分钟检查一次项目状态", model) == ScheduledTask(60, "检查项目状态")
    assert model.schema is RequestClassification


def test_parse_normal_request():
    assert parse_request("你好", FakeModel('{"scheduled":false,"interval_seconds":null,"task":null}')) is None


def test_parse_stop_request():
    model = FakeModel('{"scheduled":false,"stop":true,"interval_seconds":null,"task":null}')
    assert parse_request("停止定时任务", model) == StopTask()


def test_parse_goal_request():
    model = FakeModel('{"scheduled":false,"goal_mode":true,"stop":false,"task":"修复测试直到全部通过"}')
    assert parse_request("修复测试直到全部通过", model) == GoalTask("修复测试直到全部通过")


def test_parse_plan_request_preserves_user_constraints():
    model = FakeModel('{"scheduled":false,"plan_mode":true,"task":"整理配置"}')
    question = "请用计划模式整理配置，只修改 config.py"

    assert parse_request(question, model) == PlanTask(question)
    assert model.schema is RequestClassification


@pytest.mark.parametrize("content", [
    '{"scheduled":true,"interval_seconds":0,"task":"检查"}',
    '{"scheduled":true,"interval_seconds":60,"task":""}',
    '{"scheduled":"true","interval_seconds":60,"task":"检查"}',
])
def test_reject_invalid_schedule(content):
    with pytest.raises((ValueError, ValidationError)):
        parse_request("定时检查", FakeModel(content))


def test_reject_unparseable_model_response():
    with pytest.raises(ValueError):
        parse_request("定时检查", FakeModel("not json"))


def test_scheduled_task_invokes_engine_after_interval():
    executed = threading.Event()

    class FakeEngine:
        def invoke(self, question):
            if question == "检查状态":
                executed.set()
            return "完成"

    loop = TaskLoop(FakeEngine())
    try:
        loop.add(ScheduledTask(1, "检查状态"))
        assert not executed.wait(0.1)
        assert executed.wait(2)
    finally:
        loop.close()


def test_run_loop_processes_one_question_and_reuses_engine(tmp_path, monkeypatch):
    settings = SimpleNamespace(model=SimpleNamespace(
        model_name="test-model",
        api_key="test-key",
        base_url="https://example.test/v1",
        temperature=0,
    ))
    loaded_paths = []
    engine_calls = []

    class FakeEngine:
        def invoke(self, question):
            engine_calls.append(question)
            return "收到"

        def close(self):
            engine_calls.append("closed")

    monkeypatch.setattr(loop_module, "load_config", lambda path: loaded_paths.append(path) or settings)
    monkeypatch.setattr(loop_module, "create_chat_model", lambda config: FakeModel(
        '{"scheduled":false,"interval_seconds":null,"task":null}'
    ))
    monkeypatch.setattr(loop_module, "create_agent_engine", lambda config: FakeEngine())
    loop_module.start_loop(tmp_path)
    try:
        assert loop_module.run_loop("你好") == "Agent> 收到"
        assert loop_module.run_loop("再见") == "Agent> 收到"
    finally:
        loop_module.stop_loop()

    assert loaded_paths == [tmp_path]
    assert engine_calls == ["你好", "再见", "closed"]


def test_scheduled_input_waits_without_requesting_another_question(tmp_path, monkeypatch, capsys):
    settings = SimpleNamespace(model=SimpleNamespace(
        model_name="test-model",
        api_key="test-key",
        base_url="https://example.test/v1",
        temperature=0,
    ))
    closed = []

    class FakeEngine:
        def invoke(self, question):
            return "完成"

        def close(self):
            closed.append(True)

    monkeypatch.setattr(loop_module, "load_config", lambda path: settings)
    monkeypatch.setattr(loop_module, "create_chat_model", lambda config: FakeModel(
        '{"scheduled":true,"interval_seconds":30,"task":"随机打印一个两位数加法"}'
    ))
    monkeypatch.setattr(loop_module, "create_agent_engine", lambda config: FakeEngine())
    monkeypatch.setattr(loop_module.TaskLoop, "wait_until_stopped", lambda self: (_ for _ in ()).throw(KeyboardInterrupt()))
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("不应再次要求输入"))

    loop_module.start_loop(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        loop_module.run_loop("每30秒，帮我随机打印一个两位数加法")

    assert closed == [True]
    assert "已安排每 30 秒执行" in capsys.readouterr().out


def test_main_reads_once_and_releases_runtime(tmp_path, monkeypatch, capsys):
    calls = []
    questions = iter(["你好"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(questions))
    monkeypatch.setattr("sys.argv", ["loop.py", "--project", str(tmp_path)])
    monkeypatch.setattr(
        loop_module, "start_loop",
        lambda project, **kwargs: calls.append(("start", project)),
    )
    monkeypatch.setattr(loop_module, "run_loop", lambda question: calls.append(("run", question)) or question)
    monkeypatch.setattr(loop_module, "stop_loop", lambda: calls.append(("stop",)))

    loop_module.main()

    assert calls == [
        ("start", tmp_path),
        ("run", "你好"),
        ("stop",),
    ]
    assert "你好" in capsys.readouterr().out
