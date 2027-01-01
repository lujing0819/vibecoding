import json
import threading
from http.client import HTTPConnection
from types import SimpleNamespace

import pytest

from cdex import web
from cdex.approval import ApprovalOperation
from cdex.goal import GoalReview
from cdex.loop import GoalTask, RequestClassification
from cdex.web import WEB_PAGE, WebApplication, WorkspaceRegistry


class FakeEngine:
    def __init__(self, project_root):
        self.project_root = project_root
        self.closed = False

    def invoke(self, message, progress_callback=None):
        if progress_callback is not None:
            progress_callback({
                "type": "tool_start",
                "mode": "普通模式",
                "tool": "write_file",
            })
            progress_callback({
                "type": "tool_end",
                "mode": "普通模式",
                "tool": "write_file",
                "status": "success",
            })
        (self.project_root / "result.txt").write_text(message, encoding="utf-8")
        return f"完成: {message}"

    def close(self):
        self.closed = True

    def context_usage(self):
        return {
            "used_tokens": 1250,
            "total_tokens": 50000,
            "usage_ratio": 0.025,
            "trigger_tokens": 10000,
        }


def test_web_chat_uses_selected_workspace(tmp_path):
    created = []

    def factory(project_root):
        engine = FakeEngine(project_root)
        created.append(engine)
        return engine

    application = WebApplication(WorkspaceRegistry(factory))
    status, payload = application.handle_chat(json.dumps({
        "workspace": str(tmp_path),
        "message": "创建文件",
    }).encode())

    assert status == 200
    assert payload["answer"] == "完成: 创建文件"
    assert payload["token_usage"]["usage_ratio"] == 0.025
    assert (tmp_path / "result.txt").read_text(encoding="utf-8") == "创建文件"


def test_web_resolves_pending_approval(tmp_path):
    registry = WorkspaceRegistry(lambda project_root: FakeEngine(project_root))
    provider = web.WebApprovalProvider()
    registry._approvals[tmp_path.resolve()] = provider
    pending = threading.Event()
    result = []

    def wait_for_approval():
        pending.set()
        result.append(provider.request(ApprovalOperation(
            category="command", title="执行？", detail="pytest", tool="execute",
        )))

    worker = threading.Thread(target=wait_for_approval)
    worker.start()
    pending.wait(1)
    while not provider.pending():
        threading.Event().wait(0.01)
    approval_id = provider.pending()[0]["id"]
    status, payload = WebApplication(registry).handle_approval_resolve(json.dumps({
        "workspace": str(tmp_path), "approval_id": approval_id, "approved": True,
    }).encode())
    worker.join(1)
    assert status == 200
    assert payload == {"resolved": True, "approved": True, "approve_all": False}
    assert result == [True]


def test_homepage_accepts_empty_query_string(monkeypatch):
    servers = []
    server_factory = web.ThreadingHTTPServer

    def create_server(address, handler):
        server = server_factory((address[0], 0), handler)
        servers.append(server)
        return server

    monkeypatch.setattr(web, "ThreadingHTTPServer", create_server)
    worker = threading.Thread(target=web.serve, daemon=True)
    worker.start()
    try:
        for _ in range(100):
            if servers:
                break
            threading.Event().wait(0.01)
        assert servers
        connection = HTTPConnection("127.0.0.1", servers[0].server_port, timeout=2)
        connection.request("GET", "/?")
        response = connection.getresponse()
        assert response.status == 200
        assert b"<!doctype html>" in response.read()
        connection.close()
    finally:
        if servers:
            servers[0].shutdown()
        worker.join(timeout=2)


def test_loop_runs_in_fresh_sessions_without_blocking_chat(tmp_path, monkeypatch):
    scheduled_calls = []
    completed = threading.Event()
    created = []

    class Engine:
        def __init__(self, record_conversation):
            self.record_conversation = record_conversation
            self.calls = []

        def invoke(self, message, progress_callback=None):
            self.calls.append(message)
            if not self.record_conversation:
                progress_callback({"type": "agent", "text": "正在检查"})
                scheduled_calls.append(self)
                completed.set()
            return f"完成: {message}"

        def close(self):
            pass

    def factory(project_root, record_conversation=True):
        engine = Engine(record_conversation)
        created.append(engine)
        return engine

    class Model:
        def __init__(self, **kwargs):
            pass

        def with_structured_output(self, schema):
            return self

        def invoke(self, messages):
            return RequestClassification(scheduled=True, interval_seconds=1, task="检查")

    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(model=SimpleNamespace(
        model_name="test", api_key="test", base_url="https://example.test", temperature=0,
    )))
    monkeypatch.setattr(web, "create_chat_model", lambda config: Model())
    registry = WorkspaceRegistry(factory)
    try:
        result = registry.schedule(str(tmp_path), "每秒检查")
        assert result == {"scheduled": True, "task": "检查", "interval_seconds": 1.0}
        assert registry.invoke(str(tmp_path), "你好") == "完成: 你好"
        assert completed.wait(2)
        assert created[0].record_conversation is True
        assert scheduled_calls[0].record_conversation is False
        assert scheduled_calls[0].calls == ["检查"]
        events = registry.task_events(str(tmp_path))["events"]
        assert [event["type"] for event in events[-3:]] == [
            "scheduled_progress", "scheduled_progress", "result",
        ]
        assert events[-2]["text"] == "Agent 正在整理结果"
        assert events[-1]["answer"] == "完成: 检查"
    finally:
        registry.close()


def test_loop_without_interval_invokes_normal_session_once(tmp_path, monkeypatch):
    class Model:
        def __init__(self, **kwargs):
            pass

        def with_structured_output(self, schema):
            return self

        def invoke(self, messages):
            return RequestClassification(scheduled=False)

    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(model=SimpleNamespace(
        model_name="test", api_key="test", base_url="https://example.test", temperature=0,
    )))
    monkeypatch.setattr(web, "create_chat_model", lambda config: Model())
    registry = WorkspaceRegistry(lambda project_root: FakeEngine(project_root))
    try:
        result = registry.schedule(str(tmp_path), "你好")
        assert result["scheduled"] is False
        assert result["answer"] == "完成: 你好"
        assert result["token_usage"]["used_tokens"] == 1250
        assert registry.task_events(str(tmp_path))["events"] == []
    finally:
        registry.close()


def test_loop_stop_cancels_pending_tasks_and_allows_restart(tmp_path):
    registry = WorkspaceRegistry(lambda project_root: FakeEngine(project_root))
    application = WebApplication(registry)
    try:
        registry._task_loops[tmp_path.resolve()] = web.TaskLoop(FakeEngine(tmp_path))
        registry._task_loops[tmp_path.resolve()].add(web.ScheduledTask(60, "稍后执行"))
        body = json.dumps({"workspace": str(tmp_path)}).encode()
        status, result = application.handle_loop_stop(body)
        assert status == 200
        assert result == {"stopped": True}
        assert registry.task_events(str(tmp_path))["events"][-1]["type"] == "stopped"
        assert application.handle_loop_stop(body) == (200, {"stopped": False})
        assert tmp_path.resolve() not in registry._task_loops
    finally:
        registry.close()


def test_chat_stream_routes_scheduled_and_stop_requests(tmp_path, monkeypatch):
    class Model:
        def __init__(self, **kwargs):
            pass

        def with_structured_output(self, schema):
            return self

        def invoke(self, messages):
            question = messages[-1][1]
            if question == "每分钟检查状态":
                return RequestClassification(scheduled=True, stop=False, interval_seconds=60, task="检查状态")
            return RequestClassification(scheduled=False, stop=True)

    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(model=SimpleNamespace(
        model_name="test", api_key="test", base_url="https://example.test", temperature=0,
    )))
    monkeypatch.setattr(web, "create_chat_model", lambda config: Model())
    registry = WorkspaceRegistry(lambda project_root, record_conversation=True: FakeEngine(project_root))
    application = WebApplication(registry)
    try:
        events = []
        application.handle_chat_stream(json.dumps({"workspace": str(tmp_path), "message": "每分钟检查状态"}).encode(), events.append)
        assert events[-1]["type"] == "scheduled"
        assert events[-1]["task"] == "检查状态"
        assert tmp_path.resolve() not in registry._engines

        events = []
        application.handle_chat_stream(json.dumps({"workspace": str(tmp_path), "message": "停止定时任务"}).encode(), events.append)
        assert events[-1] == {"type": "stopped", "message": "定时任务已停止", "stopped": True}
        assert tmp_path.resolve() not in registry._task_loops
    finally:
        registry.close()


def test_chat_stream_routes_explicit_plan_without_classification(tmp_path, monkeypatch):
    def unexpected_classification(*args):
        raise AssertionError("/plan 应直接进入计划模式")

    monkeypatch.setattr(web, "parse_request", unexpected_classification)
    registry = WorkspaceRegistry(FakeEngine)
    application = WebApplication(registry)
    events = []
    try:
        application.handle_chat_stream(json.dumps({
            "workspace": str(tmp_path), "message": "/plan 检查项目",
        }).encode(), events.append)
        assert events[1]["type"] == "mode"
        assert events[1]["mode"] == "plan"
        assert events[-1]["type"] == "done"
    finally:
        registry.close()


def test_chat_stream_routes_classified_plan_to_agent(tmp_path, monkeypatch):
    question = "请用计划模式检查项目"
    calls = []

    class Model:
        def __init__(self, **kwargs):
            pass

        def with_structured_output(self, schema):
            assert schema is RequestClassification
            return self

        def invoke(self, messages):
            assert messages[-1] == ("human", question)
            return RequestClassification(scheduled=False, plan_mode=True)

    class Engine(FakeEngine):
        def invoke(self, message, progress_callback=None):
            calls.append(message)
            return "检查完成"

    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(model=SimpleNamespace(
        model_name="dummy", api_key="dummy", base_url="https://example.com", temperature=0,
    )))
    monkeypatch.setattr(web, "create_chat_model", lambda config: Model())
    registry = WorkspaceRegistry(Engine)
    events = []
    try:
        WebApplication(registry).handle_chat_stream(json.dumps({
            "workspace": str(tmp_path), "message": question,
        }).encode(), events.append)
        assert events[1]["mode"] == "plan"
        assert events[-1]["type"] == "done", events[-1]
        assert events[-1]["answer"] == "检查完成"
        assert calls == [f"/plan {question}"]
    finally:
        registry.close()


@pytest.mark.parametrize("message", ["反复修复测试直到通过", "/goal\t修复测试"])
def test_chat_stream_starts_goal_and_reports_verification(tmp_path, monkeypatch, message):
    completed = threading.Event()
    created = []
    calls = []

    class Model:
        def __init__(self, **kwargs):
            assert not message.startswith("/goal")

        def with_structured_output(self, schema):
            return self

        def invoke(self, messages):
            return RequestClassification(scheduled=False, goal_mode=True, stop=False, task="修复测试")

    class Engine:
        def __init__(self, review_mode):
            self.review_mode = review_mode
            created.append(self)

        def invoke(self, message, progress_callback=None):
            calls.append(message)
            return "测试通过" if message == "修复测试" else "继续对话"

        def stream(self, message):
            calls.append(message)
            yield "正在修复"
            yield "测试通过"

        def invoke_structured(self, message):
            assert "目标：修复测试" in message
            assert "主 Agent 结果：测试通过" in message
            return GoalReview(passed=True, feedback="")

        def close(self):
            pass

    def record_event(root, event):
        original_record_event(root, event)
        if event["type"] == "goal_finished":
            completed.set()

    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(model=SimpleNamespace(
        model_name="test", api_key="test", base_url="https://example.test", temperature=0,
    ), goal=SimpleNamespace(max_attempts=5)))
    monkeypatch.setattr(web, "create_chat_model", lambda config: Model())
    def engine_factory(project_root, review_mode=False, response_format=None):
        if review_mode:
            assert response_format is GoalReview
        return Engine(review_mode)

    registry = WorkspaceRegistry(engine_factory)
    original_record_event = registry._record_goal_event
    registry._record_goal_event = record_event
    application = WebApplication(registry)
    try:
        assert registry.invoke(str(tmp_path), "先前对话") == "继续对话"
        events = []
        application.handle_chat_stream(json.dumps({"workspace": str(tmp_path), "message": message}).encode(), events.append)
        assert events[-1] == {"type": "goal_started", "message": "目标任务已启动", "goal_started": True, "goal": "修复测试"}
        assert {event["mode"] for event in events if event["type"] == "mode"} == {"goal"}
        assert completed.wait(2)
        goal_events = registry.task_events(str(tmp_path))["events"]
        assert [event["type"] for event in goal_events] == [
            "goal_started", "goal_attempt", "goal_phase", "goal_progress", "goal_progress",
            "goal_phase", "goal_result", "goal_finished",
        ]
        assert goal_events[1]["attempt"] == 1
        assert goal_events[1]["max_attempts"] == 5
        assert [event["text"] for event in goal_events if event["type"] == "goal_progress"] == [
            "正在修复", "测试通过",
        ]
        assert goal_events[-2]["passed"] is True
        assert goal_events[-1]["status"] == "passed"
        assert len(created) == 2
        assert created[0].review_mode is False
        assert created[1].review_mode is True
        assert calls == ["先前对话", "修复测试"]
        assert registry.invoke(str(tmp_path), "后续对话") == "继续对话"
        assert len(created) == 2
        assert calls == ["先前对话", "修复测试", "后续对话"]
    finally:
        registry.close()


def test_goal_command_requires_an_objective(tmp_path):
    registry = WorkspaceRegistry(FakeEngine)
    try:
        with pytest.raises(ValueError, match="/goal <目标>"):
            registry.schedule(str(tmp_path), " /goal \t ")
        assert registry.task_events(str(tmp_path))["events"] == []
    finally:
        registry.close()


def test_goal_uses_fresh_review_engine_for_each_attempt(tmp_path, monkeypatch):
    completed = threading.Event()
    created = []
    reviews = []

    class Engine:
        def __init__(self, review_mode):
            self.review_mode = review_mode
            self.closed = False
            created.append(self)

        def invoke(self, message, progress_callback=None):
            return "已写邮件"

        def stream(self, message):
            yield "已写邮件"

        def invoke_structured(self, message):
            reviews.append(message)
            return (GoalReview(passed=False, feedback="缺少主题") if len(reviews) == 1
                    else GoalReview(passed=True, feedback=""))

        def close(self):
            self.closed = True

    monkeypatch.setattr(web, "parse_request", lambda message, model: GoalTask(message))
    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(
        model=SimpleNamespace(model_name="test", api_key="test", base_url="https://example.test", temperature=0),
        goal=SimpleNamespace(max_attempts=5),
    ))
    monkeypatch.setattr(web, "create_chat_model", lambda config: object())
    registry = WorkspaceRegistry(lambda project_root, review_mode=False, response_format=None: Engine(review_mode))
    original_record_event = registry._record_goal_event

    def record_event(root, event):
        original_record_event(root, event)
        if event["type"] == "goal_finished":
            completed.set()

    registry._record_goal_event = record_event
    try:
        registry.schedule(str(tmp_path), "写邮件并满足邮件规范.txt")
        assert completed.wait(2)
        assert [engine.review_mode for engine in created] == [False, True, True]
        assert created[0] is registry._engines[tmp_path.resolve()]
        assert all(engine.closed for engine in created[1:])
        assert all("邮件规范.txt" in prompt for prompt in reviews)
        assert registry.task_events(str(tmp_path))["events"][-1]["status"] == "passed"
    finally:
        registry.close()


def test_goal_submits_one_trace_after_all_attempts(tmp_path, monkeypatch):
    from concurrent.futures import Future

    completed = threading.Event()
    traces = []
    future = Future()
    future.set_result(tmp_path / "trace.json")
    monkeypatch.setattr(web, "submit_trace", lambda trace: traces.append(trace) or future)
    monkeypatch.setattr(web, "parse_request", lambda message, model: GoalTask(message))
    monkeypatch.setattr(web, "load_config", lambda root: SimpleNamespace(
        model=SimpleNamespace(model_name="test", api_key="key", base_url="https://example.test", temperature=0),
        goal=SimpleNamespace(max_attempts=2),
    ))
    monkeypatch.setattr(web, "create_chat_model", lambda config: object())

    class Engine:
        def __init__(self, review_mode):
            self.review_mode = review_mode

        def stream(self, message):
            yield "完成"

        def invoke_structured(self, message):
            return GoalReview(passed=True, feedback="")

        def close(self):
            pass

    registry = WorkspaceRegistry(lambda project_root, review_mode=False, response_format=None: Engine(review_mode))
    monkeypatch.setattr(registry, "_record_goal_event", lambda root, event: (
        completed.set() if event["type"] == "goal_finished" else None,
    ))
    try:
        registry.schedule(str(tmp_path), "完成目标")
        assert completed.wait(2)
        registry._goals[tmp_path.resolve()].close()
        assert len(traces) == 1
        assert traces[0]["mode"] == "goal"
        assert traces[0]["status"] == "passed"
        assert traces[0]["events"][-1]["type"] == "goal_finished"
    finally:
        registry.close()


def test_task_events_are_returned_in_bounded_batches(tmp_path):
    registry = WorkspaceRegistry()
    root = tmp_path.resolve()
    registry._task_events[root] = [{"type": "goal_progress", "text": str(index)} for index in range(205)]

    first = registry.task_events(str(tmp_path))
    second = registry.task_events(str(tmp_path), first["next"])
    third = registry.task_events(str(tmp_path), second["next"])

    assert [len(batch["events"]) for batch in (first, second, third)] == [100, 100, 5]
    assert third["next"] == 205
    assert registry.task_events(str(tmp_path), 205) == {"events": [], "next": 205}


def test_web_context_usage_does_not_create_engine_for_new_workspace(tmp_path, monkeypatch):
    created = []
    registry = WorkspaceRegistry(lambda project_root: created.append(project_root))
    application = WebApplication(registry)

    class CompressionConfig:
        total_tokens = 50000
        trigger_tokens = 10000

    monkeypatch.setattr(
        web,
        "load_config",
        lambda root: SimpleNamespace(context_compression=CompressionConfig()),
    )
    status, payload = application.handle_context_usage(json.dumps({
        "workspace": str(tmp_path),
    }).encode())

    assert status == 200
    assert payload == {
        "used_tokens": 0,
        "total_tokens": 50000,
        "usage_ratio": 0.0,
        "trigger_tokens": 10000,
    }
    assert created == []


def test_web_reuses_engine_for_same_workspace(tmp_path):
    created = []

    def factory(project_root):
        created.append(project_root)
        return FakeEngine(project_root)

    application = WebApplication(WorkspaceRegistry(factory))
    body = json.dumps({"workspace": str(tmp_path), "message": "hello"}).encode()
    application.handle_chat(body)
    application.handle_chat(body)

    assert created == [tmp_path.resolve()]


def test_web_rejects_missing_workspace(tmp_path):
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))
    status, payload = application.handle_chat(json.dumps({
        "workspace": str(tmp_path / "missing"),
        "message": "hello",
    }).encode())

    assert status == 400
    assert "workspace 不存在" in payload["error"]


def test_web_selects_workspace_with_native_selector(tmp_path):
    application = WebApplication(
        WorkspaceRegistry(lambda **kwargs: None),
        workspace_selector=lambda: str(tmp_path),
    )

    status, payload = application.handle_workspace_select()

    assert status == 200
    assert payload == {"workspace": str(tmp_path)}


def test_web_workspace_selection_can_be_cancelled():
    application = WebApplication(
        WorkspaceRegistry(lambda **kwargs: None),
        workspace_selector=lambda: "",
    )

    status, payload = application.handle_workspace_select()

    assert status == 200
    assert payload == {"workspace": ""}


def test_web_lists_workspace_tree_directories_first(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("pass", encoding="utf-8")
    (tmp_path / "README.md").write_text("readme", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_workspace_tree(json.dumps({
        "workspace": str(tmp_path),
        "path": "",
    }).encode())

    assert status == 200
    assert payload["entries"] == [
        {"name": "src", "path": "src", "type": "directory"},
        {"name": "README.md", "path": "README.md", "type": "file"},
    ]


def test_web_tree_rejects_path_outside_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_workspace_tree(json.dumps({
        "workspace": str(workspace),
        "path": "..",
    }).encode())

    assert status == 400
    assert "超出 workspace" in payload["error"]


def test_web_runs_python_file_with_console_python(tmp_path):
    script = tmp_path / "hello.py"
    script.write_text("print('来自 workspace 的中文输出')", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_python_run(json.dumps({
        "workspace": str(tmp_path),
        "path": "hello.py",
    }).encode())

    assert status == 200
    assert payload == {"exit_code": 0, "output": "来自 workspace 的中文输出"}


def test_web_rejects_running_non_python_file(tmp_path):
    (tmp_path / "notes.txt").write_text("text", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_python_run(json.dumps({
        "workspace": str(tmp_path),
        "path": "notes.txt",
    }).encode())

    assert status == 400
    assert "只允许运行 Python 文件" in payload["error"]


def test_windows_workspace_selector_uses_sta_dialog(monkeypatch, tmp_path):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stdout=str(tmp_path), stderr="")

    monkeypatch.setattr(web.sys, "platform", "win32")
    monkeypatch.setattr(web.subprocess, "run", fake_run)

    assert web.select_workspace() == str(tmp_path.resolve())
    assert "-STA" in captured["command"]
    assert captured["kwargs"]["timeout"] == 300
    assert "$owner.ShowInTaskbar = $true" in captured["command"][-1]
    assert "$owner.Activate()" in captured["command"][-1]
    assert "$owner.Opacity = 0" not in captured["command"][-1]


def test_web_page_keeps_javascript_newline_escaped():
    assert "data.output?'\\n'+data.output" in WEB_PAGE
    assert "data.output?'\n'+data.output" not in WEB_PAGE
    assert "event.task+'\\n'+(event.answer||'任务已完成')" in WEB_PAGE
    assert "event.task+'\n'+(event.answer||'任务已完成')" not in WEB_PAGE
    assert "approval.title+'\\n'+approval.detail" in WEB_PAGE
    assert "approval.title+'\n'+approval.detail" not in WEB_PAGE
    assert "本次全部允许" in WEB_PAGE


def test_web_page_routes_all_messages_through_chat_stream():
    assert "if(message==='/loop')" not in WEB_PAGE
    assert "loopArmed" not in WEB_PAGE
    assert "event.type==='scheduled'||event.type==='goal_started'||event.type==='stopped'" in WEB_PAGE
    assert "agentMode.textContent={goal:'目标模式',loop:'定时模式',normal:'普通模式'" in WEB_PAGE
    assert "plan:'计划模式'" in WEB_PAGE
    assert "else if(event.type==='goal_attempt')addLoop('开始第 '+event.attempt+'/'+event.max_attempts+' 次尝试：'" in WEB_PAGE
    assert "else if(event.type==='scheduled_progress')addLoop(event.task+'：'+(event.text||'执行中'))" in WEB_PAGE
    assert "event.text||event.message||'后台任务状态已更新'" in WEB_PAGE
    assert "else if(event.type==='goal_finished')addLoop('目标模式已结束：'" in WEB_PAGE
    assert "else if(event.type==='goal_progress')addLoop('第 '+event.attempt+' 次尝试过程：'+(event.text||'执行中').slice(0,100))" in WEB_PAGE
    assert "if(event.type==='goal_phase'){addLoop('第 '+event.attempt+' 次尝试：'" in WEB_PAGE
    assert "refreshLoopEvents().catch(e=>add(String(e),'error'))" in WEB_PAGE
    assert "await refreshLoopEvents()" not in WEB_PAGE


def test_web_reads_workspace_file_for_editor(tmp_path):
    (tmp_path / "app.py").write_text("print('hello')", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_file_read(json.dumps({
        "workspace": str(tmp_path),
        "path": "app.py",
    }).encode())

    assert status == 200
    assert payload == {"path": "app.py", "content": "print('hello')"}


def test_web_file_read_rejects_outside_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_file_read(json.dumps({
        "workspace": str(workspace),
        "path": "../secret.txt",
    }).encode())

    assert status == 400
    assert "超出 workspace" in payload["error"]


def test_web_deletes_workspace_file(tmp_path):
    target = tmp_path / "remove.txt"
    target.write_text("remove", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_file_delete(json.dumps({
        "workspace": str(tmp_path),
        "path": "remove.txt",
    }).encode())

    assert status == 200
    assert payload == {"path": "remove.txt", "deleted": True}
    assert not target.exists()


def test_web_file_delete_rejects_directory_and_outside_path(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "folder").mkdir()
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    directory_status, directory_payload = application.handle_file_delete(json.dumps({
        "workspace": str(workspace),
        "path": "folder",
    }).encode())
    outside_status, outside_payload = application.handle_file_delete(json.dumps({
        "workspace": str(workspace),
        "path": "../secret.txt",
    }).encode())

    assert directory_status == 400
    assert "普通文件" in directory_payload["error"]
    assert outside_status == 400
    assert "超出 workspace" in outside_payload["error"]
    assert (tmp_path / "secret.txt").exists()


def test_web_file_delete_rejects_symlink(tmp_path):
    target = tmp_path / "target.txt"
    target.write_text("keep", encoding="utf-8")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(target)
    except OSError:
        return
    application = WebApplication(WorkspaceRegistry(lambda **kwargs: None))

    status, payload = application.handle_file_delete(json.dumps({
        "workspace": str(tmp_path),
        "path": "link.txt",
    }).encode())

    assert status == 400
    assert "符号链接" in payload["error"]
    assert target.read_text(encoding="utf-8") == "keep"


def test_web_page_auto_refreshes_and_confirms_file_deletion():
    assert "/api/file/delete" in WEB_PAGE
    assert "confirm('确定永久删除 '" in WEB_PAGE
    assert "setInterval(()=>refreshTree().catch(()=>{}),2000)" in WEB_PAGE
    assert "finally{button.disabled=false;msg.focus();refreshTree()" in WEB_PAGE


def test_web_chat_stream_emits_progress_and_explicit_done(tmp_path, monkeypatch):
    monkeypatch.setattr(web.WorkspaceRegistry, "schedule", lambda self, workspace, message, progress_callback=None: {
        "scheduled": False,
        "answer": self.invoke(workspace, message, progress_callback),
        "token_usage": self.context_usage(workspace),
    })
    application = WebApplication(WorkspaceRegistry(lambda project_root: FakeEngine(project_root)))
    events = []

    application.handle_chat_stream(json.dumps({
        "workspace": str(tmp_path),
        "message": "创建文件",
    }).encode(), events.append)

    assert [event["type"] for event in events] == [
        "started", "initializing", "tool_start", "tool_end", "done"
    ]
    assert events[-1] == {
        "type": "done",
        "message": "执行完毕",
        "answer": "完成: 创建文件",
        "token_usage": {
            "used_tokens": 1250,
            "total_tokens": 50000,
            "usage_ratio": 0.025,
            "trigger_tokens": 10000,
        },
    }
    assert events[1]["message"] == "正在初始化工作区和执行沙箱"
    assert events[2]["message"] == "正在执行工具 write_file"
    assert events[3]["message"] == "工具 write_file 执行完成"


def test_web_chat_stream_emits_heartbeat_during_long_execution(tmp_path, monkeypatch):
    release = threading.Event()

    class SlowEngine:
        def invoke(self, message, progress_callback=None):
            release.wait(timeout=1)
            return "完成"

    ticks = iter([0.0, 2.1, 2.1])
    monkeypatch.setattr(web.time, "monotonic", lambda: next(ticks, 2.1))
    real_get = web.queue.Queue.get

    def immediate_timeout(self, block=True, timeout=None):
        if self.empty():
            release.set()
            raise web.queue.Empty
        return real_get(self, block=block, timeout=timeout)

    monkeypatch.setattr(web.queue.Queue, "get", immediate_timeout)
    monkeypatch.setattr(web.WorkspaceRegistry, "schedule", lambda self, workspace, message, progress_callback=None: {
        "scheduled": False, "answer": self.invoke(workspace, message, progress_callback),
        "token_usage": {},
    })
    application = WebApplication(WorkspaceRegistry(lambda project_root: SlowEngine()))
    events = []

    application.handle_chat_stream(json.dumps({
        "workspace": str(tmp_path),
        "message": "长任务",
    }).encode(), events.append)

    assert events[1] == {
        "type": "heartbeat",
        "message": "仍在执行，已用时 2 秒",
        "elapsed_seconds": 2,
    }
    assert events[-1]["type"] == "done"


def test_web_page_consumes_stream_and_shows_completion():
    assert "/api/chat/stream" in WEB_PAGE
    assert "res.body.getReader()" in WEB_PAGE
    assert "if(event.answer)add(event.answer,'agent')" in WEB_PAGE
    assert "add('执行完毕','agent')" in WEB_PAGE
    assert "if(finished)await reader.cancel()" in WEB_PAGE
    assert "status.remove()" in WEB_PAGE
    assert "pending.split('\\n')" in WEB_PAGE
    assert "pending.split('\n')" not in WEB_PAGE
    assert "renderTokenUsage(event.token_usage)" in WEB_PAGE
    assert "/api/context/usage" in WEB_PAGE
    assert 'role="progressbar"' in WEB_PAGE


def test_web_progress_messages_include_tool_names():
    assert web._web_progress_message({
        "type": "tool_start", "tool": "read_file"
    }) == "正在执行工具 read_file"
    assert web._web_progress_message({
        "type": "nested_tool_start", "tool": "local_execute"
    }) == "代码工具正在执行 local_execute"
    assert web._web_progress_message({
        "type": "sub_agent_tool_start", "tool": "read_file"
    }) == "sub_agent 正在执行工具 read_file"
    assert "event.source==='sub_agent'" in web.WEB_PAGE
    assert "event.type==='goal_sub_agent'" in web.WEB_PAGE
