import json
import threading
from types import SimpleNamespace

from cdex import web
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


def test_web_page_keeps_javascript_newline_escaped():
    assert "data.output?'\\n'+data.output" in WEB_PAGE
    assert "data.output?'\n'+data.output" not in WEB_PAGE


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


def test_web_chat_stream_emits_progress_and_explicit_done(tmp_path):
    application = WebApplication(WorkspaceRegistry(lambda project_root: FakeEngine(project_root)))
    events = []

    application.handle_chat_stream(json.dumps({
        "workspace": str(tmp_path),
        "message": "创建文件",
    }).encode(), events.append)

    assert [event["type"] for event in events] == [
        "started", "tool_start", "tool_end", "done"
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
    assert events[1]["message"] == "正在执行工具 write_file"
    assert events[2]["message"] == "工具 write_file 执行完成"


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
    assert "if(event.answer)add(event.answer,'agent');add('执行完毕','agent')" in WEB_PAGE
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
