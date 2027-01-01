"""提供 cdex 的本地 Web 服务、工作区文件接口和浏览器交互页面。"""

from __future__ import annotations

import json
import inspect
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cdex.config import load_config
from cdex.engine import AgentEngine, create_agent_engine, plan_command_task
from cdex.goal import GoalReview, GoalRunner
from cdex.loop import GoalTask, PlanTask, ScheduledTask, StopTask, TaskLoop, parse_request
from cdex.model import create_chat_model
from cdex.safeguard import QueryRejected, SafeguardUnavailable, check_query
from cdex.trace import log_trace_failure, submit_trace
from cdex.clients.web_approval import WebApprovalProvider


class WorkspaceRegistry:
    """为每个 workspace 维护独立会话，并串行执行共享沙箱任务。"""

    def __init__(self, engine_factory: Callable[..., AgentEngine] = create_agent_engine) -> None:
        """保存引擎工厂，并创建工作区引擎缓存和执行串行锁。"""
        self._engine_factory = engine_factory
        self._engines: dict[Path, AgentEngine] = {}
        self._lock = threading.RLock()
        self._execution_lock = threading.Lock()
        self._task_loops: dict[Path, TaskLoop] = {}
        self._task_events: dict[Path, list[dict[str, Any]]] = {}
        self._task_lock = threading.RLock()
        self._goals: dict[Path, GoalRunner] = {}
        self._approvals: dict[Path, WebApprovalProvider] = {}

    def _create_engine(self, root: Path, **kwargs: Any) -> AgentEngine:
        parameters = inspect.signature(self._engine_factory).parameters
        accepts_kwargs = any(value.kind == inspect.Parameter.VAR_KEYWORD for value in parameters.values())
        if "approval_provider" in parameters or accepts_kwargs:
            provider = self._approvals.get(root)
            if provider is None:
                provider = WebApprovalProvider(timeout_seconds=load_config(root).approval.timeout_seconds)
                self._approvals[root] = provider
            kwargs["approval_provider"] = provider
        return self._engine_factory(project_root=root, **kwargs)

    def schedule(
        self,
        workspace: str,
        message: str,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        root = _validate_workspace(workspace)
        parts = message.split(maxsplit=1)
        if not parts:
            raise ValueError("任务内容不能为空")
        goal_command = parts[0] == "/goal"
        if goal_command and len(parts) == 1:
            raise ValueError("用法：/goal <目标>")
        if goal_command:
            scheduled = GoalTask(check_query(parts[1].strip()))
        else:
            message = check_query(message)
        if plan_command_task(message) is not None:
            if progress_callback is not None:
                progress_callback({"type": "mode", "mode": "plan"})
            return {"scheduled": False, "answer": self.invoke(workspace, message, progress_callback),
                    "token_usage": self.context_usage(workspace)}
        settings = load_config(root)
        if not goal_command:
            model = create_chat_model(settings.model)
            scheduled = parse_request(message, model)
        if isinstance(scheduled, StopTask):
            if progress_callback is not None:
                progress_callback({"type": "mode", "mode": "stop"})
            return self.stop_tasks(workspace)
        if isinstance(scheduled, GoalTask):
            scheduled = GoalTask(check_query(scheduled.goal))
            if progress_callback is not None:
                progress_callback({"type": "mode", "mode": "goal"})
            with self._task_lock:
                if root in self._goals:
                    raise ValueError("当前工作区已有正在执行的目标")
                attempt_traces: list[dict[str, Any]] = []
                goal_events: list[dict[str, Any]] = []

                def record_goal_event(event: dict[str, Any]) -> None:
                    goal_events.append(event)
                    self._record_goal_event(root, event)

                def finish_goal_trace() -> None:
                    status = next((event["status"] for event in reversed(goal_events)
                                   if event["type"] == "goal_finished"), "stopped")
                    submit_trace({"mode": "goal", "workspace": str(root), "goal": scheduled.goal,
                                  "status": status, "attempts": attempt_traces,
                                  "events": goal_events}).add_done_callback(log_trace_failure)

                self._task_events.setdefault(root, []).append({
                    "type": "goal_started", "goal": scheduled.goal, "time": time.time(),
                })
                runner = GoalRunner(
                    scheduled.goal,
                    lambda prompt: self.invoke(workspace, prompt),
                    lambda prompt: self._review_goal(root, prompt),
                    record_goal_event,
                    max_attempts=settings.goal.max_attempts,
                    stream_agent=lambda prompt: self.stream(
                        workspace, prompt, trace_sink=attempt_traces.append,
                        progress_callback=lambda event: record_goal_event({
                            "type": "goal_sub_agent", "goal": scheduled.goal,
                            "text": _web_progress_message(event),
                        }) if event.get("source") == "sub_agent" else None,
                    ),
                    on_complete=finish_goal_trace,
                )
                self._goals[root] = runner
                runner.start()
            return {"goal_started": True, "goal": scheduled.goal}
        if isinstance(scheduled, PlanTask):
            if progress_callback is not None:
                progress_callback({"type": "mode", "mode": "plan"})
            return {"scheduled": False, "answer": self.invoke(workspace, f"/plan {scheduled.task}", progress_callback),
                    "token_usage": self.context_usage(workspace)}
        if scheduled is None:
            if progress_callback is not None:
                progress_callback({"type": "mode", "mode": "normal"})
            return {"scheduled": False, "answer": self.invoke(workspace, message, progress_callback),
                    "token_usage": self.context_usage(workspace)}
        scheduled = ScheduledTask(scheduled.interval_seconds, check_query(scheduled.task))
        if progress_callback is not None:
            progress_callback({"type": "mode", "mode": "loop"})
        with self._task_lock:
            loop = self._task_loops.get(root)
            if loop is None:
                registry = self

                class FreshTaskEngine:
                    def invoke(self, task: str) -> str:
                        engine = registry._create_engine(root, record_conversation=False)
                        try:
                            registry._record_task_progress(root, task, {
                                "type": "scheduled_started",
                                "text": "开始执行",
                            })
                            return engine.invoke(
                                task,
                                progress_callback=lambda event: registry._record_task_progress(
                                    root, task, event,
                                ),
                            )
                        finally:
                            engine.close()

                    def close(self) -> None:
                        pass

                loop = TaskLoop(FreshTaskEngine(), on_result=lambda task, answer, error: self._record_task_result(
                    root, task, answer, error,
                ))
                self._task_loops[root] = loop
            self._task_events.setdefault(root, []).append({
                "type": "scheduled", "task": scheduled.task,
                "interval_seconds": scheduled.interval_seconds,
                "time": time.time(),
            })
            loop.add(scheduled)
        return {"scheduled": True, "task": scheduled.task, "interval_seconds": scheduled.interval_seconds}

    def task_events(self, workspace: str, since: int = 0) -> dict[str, Any]:
        root = _validate_workspace(workspace)
        with self._task_lock:
            events = self._task_events.get(root, [])
            start = min(max(0, since), len(events))
            batch = events[start:start + 100]
            return {"events": batch, "next": start + len(batch)}

    def stop_tasks(self, workspace: str) -> dict[str, Any]:
        root = _validate_workspace(workspace)
        with self._task_lock:
            loop = self._task_loops.pop(root, None)
            goal = self._goals.pop(root, None)
            if loop is not None:
                loop.stop()
            if goal is not None:
                goal.stop()
            if loop is not None or goal is not None:
                self._task_events.setdefault(root, []).append({"type": "stopped", "time": time.time()})
        return {"stopped": loop is not None or goal is not None}

    def _record_goal_event(self, root: Path, event: dict[str, Any]) -> None:
        with self._task_lock:
            self._task_events.setdefault(root, []).append({**event, "time": time.time()})
            if event["type"] == "goal_finished":
                self._goals.pop(root, None)

    def _review_goal(self, root: Path, prompt: str) -> GoalReview:
        engine = self._engine_factory(project_root=root, review_mode=True, response_format=GoalReview)
        try:
            return engine.invoke_structured(
                f"审核工作区：{root}。文件工具中的 / 对应此目录。\n\n{prompt}"
            )
        finally:
            engine.close()

    def _record_task_result(self, root: Path, task: ScheduledTask, answer: str | None, error: Exception | None) -> None:
        with self._task_lock:
            self._task_events.setdefault(root, []).append({
                "type": "error" if error is not None else "result",
                "task": task.task, "answer": answer, "error": str(error) if error is not None else None,
                "time": time.time(),
            })

    def _record_task_progress(self, root: Path, task: str, event: dict[str, Any]) -> None:
        with self._task_lock:
            self._task_events.setdefault(root, []).append({
                "type": "scheduled_progress",
                "task": task,
                "text": _web_progress_message(event),
                "time": time.time(),
            })

    def invoke(
        self,
        workspace: str,
        message: str,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """执行一次调用并返回结果。"""
        root = _validate_workspace(workspace)
        if not message.strip():
            raise ValueError("消息不能为空")
        message = check_query(message)
        with self._lock:
            engine = self._engines.get(root)
            if engine is None:
                if progress_callback is not None:
                    progress_callback({"type": "initializing"})
                engine = self._create_engine(root)
                self._engines[root] = engine
        with self._execution_lock:
            return engine.invoke(message, progress_callback=progress_callback)

    def stream(self, workspace: str, message: str,
               trace_sink: Callable[[dict[str, Any]], None] | None = None,
               progress_callback: Callable[[dict[str, Any]], None] | None = None) -> Iterator[str]:
        root = _validate_workspace(workspace)
        if not message.strip():
            raise ValueError("消息不能为空")
        message = check_query(message)
        with self._lock:
            engine = self._engines.get(root)
            if engine is None:
                engine = self._create_engine(root)
                self._engines[root] = engine
        with self._execution_lock:
            if isinstance(engine, AgentEngine):
                yield from engine.stream(message, trace_sink=trace_sink, progress_callback=progress_callback)
            else:
                yield from engine.stream(message)

    def context_usage(self, workspace: str) -> dict[str, int | float]:
        """返回工作区现有会话的 token 使用量，不为查询操作创建引擎。"""
        root = _validate_workspace(workspace)
        with self._lock:
            engine = self._engines.get(root)
        if engine is not None and hasattr(engine, "context_usage"):
            return engine.context_usage()
        config = load_config(root).context_compression
        return {
            "used_tokens": 0,
            "total_tokens": config.total_tokens,
            "usage_ratio": 0.0,
            "trigger_tokens": config.trigger_tokens,
        }

    def resolve_approval(self, workspace: str, approval_id: str, approved: bool,
                         approve_all: bool = False) -> bool:
        root = _validate_workspace(workspace)
        with self._lock:
            provider = self._approvals.get(root)
        return provider.resolve(approval_id, approved, approve_all) if provider is not None else False

    def run_python(self, workspace: str, relative_path: str) -> dict[str, Any]:
        """校验工作区 Python 文件后，在本机子进程中运行并合并标准输出/错误。"""
        root = _validate_workspace(workspace)
        target = (root / relative_path).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError("运行文件不存在或超出 workspace")
        if target.suffix.lower() != ".py":
            raise ValueError("只允许运行 Python 文件")
        with self._execution_lock:
            environment = os.environ.copy()
            environment["PYTHONIOENCODING"] = "utf-8"
            environment["PYTHONUTF8"] = "1"
            completed = subprocess.run(
                [sys.executable, str(target)],
                cwd=root,
                capture_output=True,
                env=environment,
                timeout=120,
                check=False,
            )
        output = _decode_process_output(completed.stdout)
        if completed.stderr:
            error_output = _decode_process_output(completed.stderr)
            output = f"{output}\n{error_output}" if output else error_output
        return {"exit_code": completed.returncode, "output": output.rstrip()}

    def close(self) -> None:
        """释放当前对象持有的资源。"""
        with self._task_lock:
            loops = tuple(self._task_loops.values())
            goals = tuple(self._goals.values())
            self._task_loops.clear()
            self._goals.clear()
        for loop in loops:
            loop.close()
        for goal in goals:
            goal.close()
        with self._lock:
            engines = tuple(self._engines.values())
            self._engines.clear()
        for engine in engines:
            engine.close()
        for provider in self._approvals.values():
            provider.close()
        self._approvals.clear()


class WebApplication:
    """实现与 HTTP 无关的 Web 业务处理，便于独立测试每个接口。"""
    def __init__(
        self,
        registry: WorkspaceRegistry | None = None,
        workspace_selector: Callable[[], str] | None = None,
    ) -> None:
        """注入工作区注册表和原生目录选择器。"""
        self.registry = registry or WorkspaceRegistry()
        self._workspace_selector = workspace_selector or select_workspace

    def handle_loop(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("workspace"), str) or not isinstance(payload.get("message"), str):
                raise ValueError("workspace 和 message 必须是字符串")
            return HTTPStatus.OK, self.registry.schedule(payload["workspace"], payload["message"])
        except QueryRejected as error:
            return HTTPStatus.FORBIDDEN, {"error": str(error)}
        except SafeguardUnavailable as error:
            return HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)}
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}
        except Exception as error:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)}

    def handle_loop_events(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("workspace"), str):
                raise ValueError("workspace 必须是字符串")
            since = payload.get("since", 0)
            if type(since) is not int or since < 0:
                raise ValueError("since 必须是非负整数")
            return HTTPStatus.OK, self.registry.task_events(payload["workspace"], since)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}

    def handle_loop_stop(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("workspace"), str):
                raise ValueError("workspace 必须是字符串")
            return HTTPStatus.OK, self.registry.stop_tasks(payload["workspace"])
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}

    def handle_workspace_select(self) -> tuple[int, dict[str, str]]:
        """处理请求并返回标准响应。"""
        try:
            workspace = self._workspace_selector()
            return HTTPStatus.OK, {"workspace": workspace}
        except Exception as error:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)}

    def handle_chat(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """处理请求并返回标准响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            message = payload.get("message")
            if not isinstance(workspace, str) or not isinstance(message, str):
                raise ValueError("workspace 和 message 必须是字符串")
            answer = self.registry.invoke(workspace, message)
            return HTTPStatus.OK, {
                "answer": answer,
                "workspace": str(Path(workspace).resolve()),
                "token_usage": self.registry.context_usage(workspace),
            }
        except QueryRejected as error:
            return HTTPStatus.FORBIDDEN, {"error": str(error)}
        except SafeguardUnavailable as error:
            return HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)}
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}
        except Exception as error:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)}

    def handle_chat_stream(
        self,
        body: bytes,
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        """处理请求并返回标准响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            message = payload.get("message")
            if not isinstance(workspace, str) or not isinstance(message, str):
                raise ValueError("workspace 和 message 必须是字符串")
            emit({"type": "started", "message": "开始执行"})
            events: queue.Queue[dict[str, Any]] = queue.Queue()
            started_at = time.monotonic()

            def run_agent() -> None:
                """在后台线程运行 Agent，并把进度或终态写入线程安全队列。"""
                try:
                    result = self.registry.schedule(
                        workspace,
                        message,
                        progress_callback=lambda event: events.put({
                            **event,
                            "message": _web_progress_message(event),
                        }),
                    )
                    if result.get("scheduled"):
                        events.put({"type": "scheduled", "message": "定时任务已安排", **result})
                    elif result.get("goal_started"):
                        events.put({"type": "goal_started", "message": "目标任务已启动", **result})
                    elif "stopped" in result:
                        events.put({"type": "stopped", "message": "定时任务已停止" if result["stopped"] else "当前没有运行中的定时任务", **result})
                    else:
                        events.put({"type": "done", "message": "执行完毕", "answer": result["answer"],
                                    "token_usage": result["token_usage"]})
                except (QueryRejected, SafeguardUnavailable) as error:
                    events.put({"type": "error", "message": str(error)})
                except Exception as error:
                    events.put({"type": "error", "message": f"执行失败：{error}"})

            worker = threading.Thread(target=run_agent, name="cdex-web-agent", daemon=True)
            worker.start()
            while True:
                try:
                    event = events.get(timeout=2)
                except queue.Empty:
                    elapsed = int(time.monotonic() - started_at)
                    emit({
                        "type": "heartbeat",
                        "message": f"仍在执行，已用时 {elapsed} 秒",
                        "elapsed_seconds": elapsed,
                    })
                    continue
                emit(event)
                if event.get("type") in {"done", "scheduled", "goal_started", "stopped", "error"}:
                    return
        except Exception as error:
            emit({"type": "error", "message": f"执行失败：{error}"})

    def handle_context_usage(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """返回指定工作区当前会话的上下文 token 使用情况。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("workspace"), str):
                raise ValueError("workspace 必须是字符串")
            return HTTPStatus.OK, self.registry.context_usage(payload["workspace"])
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}
        except Exception as error:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)}

    def handle_approval_resolve(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            approval_id = payload.get("approval_id")
            approved = payload.get("approved")
            approve_all = payload.get("approve_all", False)
            if (not isinstance(workspace, str) or not isinstance(approval_id, str)
                    or type(approved) is not bool or type(approve_all) is not bool):
                raise ValueError("workspace、approval_id 和 approved 格式无效")
            resolved = self.registry.resolve_approval(workspace, approval_id, approved, approve_all)
            if not resolved:
                return HTTPStatus.NOT_FOUND, {"error": "审批单不存在或已处理"}
            return HTTPStatus.OK, {
                "resolved": True, "approved": approved, "approve_all": approve_all,
            }
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}

    def handle_workspace_tree(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """处理请求并返回标准响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            relative = payload.get("path", "")
            if not isinstance(workspace, str) or not isinstance(relative, str):
                raise ValueError("workspace 和 path 必须是字符串")
            root = _validate_workspace(workspace)
            directory = (root / relative).resolve()
            if directory != root and root not in directory.parents:
                raise ValueError("目录路径超出 workspace")
            if not directory.is_dir():
                raise ValueError("请求路径不是目录")
            entries = []
            for child in sorted(directory.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold())):
                child_relative = child.relative_to(root).as_posix()
                entries.append({
                    "name": child.name,
                    "path": child_relative,
                    "type": "directory" if child.is_dir() and not child.is_symlink() else "file",
                })
            return HTTPStatus.OK, {"entries": entries}
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, OSError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}

    def handle_python_run(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """处理请求并返回标准响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            path = payload.get("path")
            if not isinstance(workspace, str) or not isinstance(path, str):
                raise ValueError("workspace 和 path 必须是字符串")
            return HTTPStatus.OK, self.registry.run_python(workspace, path)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}
        except subprocess.TimeoutExpired:
            return HTTPStatus.REQUEST_TIMEOUT, {"error": "Python 程序运行超时（120 秒）"}
        except OSError as error:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(error)}

    def handle_file_read(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """处理请求并返回标准响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            relative = payload.get("path")
            if not isinstance(workspace, str) or not isinstance(relative, str):
                raise ValueError("workspace 和 path 必须是字符串")
            root = _validate_workspace(workspace)
            requested = root / relative
            if requested.is_symlink():
                raise ValueError("不能删除符号链接")
            target = requested.resolve()
            if root not in target.parents or not target.is_file():
                raise ValueError("文件不存在或超出 workspace")
            if target.stat().st_size > 1_000_000:
                raise ValueError("文件超过 1MB，无法预览")
            content = target.read_text(encoding="utf-8", errors="replace")
            return HTTPStatus.OK, {"path": target.relative_to(root).as_posix(), "content": content}
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, OSError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}

    def handle_file_delete(self, body: bytes) -> tuple[int, dict[str, Any]]:
        """处理请求并返回标准响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象")
            workspace = payload.get("workspace")
            relative = payload.get("path")
            if not isinstance(workspace, str) or not isinstance(relative, str):
                raise ValueError("workspace 和 path 必须是字符串")
            root = _validate_workspace(workspace)
            target = (root / relative).resolve()
            if root not in target.parents:
                raise ValueError("文件路径超出 workspace")
            if not target.is_file():
                raise ValueError("只能删除 workspace 内的普通文件")
            deleted_path = target.relative_to(root).as_posix()
            target.unlink()
            return HTTPStatus.OK, {"path": deleted_path, "deleted": True}
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, OSError) as error:
            return HTTPStatus.BAD_REQUEST, {"error": str(error)}


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    """启动本地多线程 HTTP 服务，并在退出时释放所有工作区引擎。"""
    application = WebApplication()

    class Handler(BaseHTTPRequestHandler):
        """把 HTTP 路由映射到 WebApplication 的纯业务方法。"""
        def do_GET(self) -> None:
            """返回单页应用或健康检查结果。"""
            path = urlsplit(self.path).path
            if path == "/":
                self._send(HTTPStatus.OK, WEB_PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:
            """校验请求体大小，并分派聊天、文件和运行接口。"""
            if self.path == "/api/workspace/select":
                status, payload = application.handle_workspace_select()
                self._send_json(status, payload)
                return
            if self.path not in {"/api/chat", "/api/chat/stream", "/api/loop", "/api/loop/events", "/api/loop/stop", "/api/context/usage", "/api/workspace/tree", "/api/run/python", "/api/file/read", "/api/file/delete", "/api/approval/resolve"}:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length > 1_000_000:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "请求体过大"})
                return
            body = self.rfile.read(length)
            if self.path == "/api/chat/stream":
                self._stream_chat(body)
                return
            if self.path == "/api/loop":
                status, payload = application.handle_loop(body)
            elif self.path == "/api/loop/events":
                status, payload = application.handle_loop_events(body)
            elif self.path == "/api/loop/stop":
                status, payload = application.handle_loop_stop(body)
            elif self.path == "/api/workspace/tree":
                status, payload = application.handle_workspace_tree(body)
            elif self.path == "/api/context/usage":
                status, payload = application.handle_context_usage(body)
            elif self.path == "/api/run/python":
                status, payload = application.handle_python_run(body)
            elif self.path == "/api/file/read":
                status, payload = application.handle_file_read(body)
            elif self.path == "/api/file/delete":
                status, payload = application.handle_file_delete(body)
            elif self.path == "/api/approval/resolve":
                status, payload = application.handle_approval_resolve(body)
            else:
                status, payload = application.handle_chat(body)
            self._send_json(status, payload)

        def _stream_chat(self, body: bytes) -> None:
            """以 NDJSON 逐行发送 Agent 进度、心跳和最终结果。"""
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            def emit(event: dict[str, Any]) -> None:
                """序列化单个事件并立即 flush，避免代理或浏览器缓冲。"""
                line = json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n"
                self.wfile.write(line)
                self.wfile.flush()

            try:
                application.handle_chat_stream(body, emit)
            except (BrokenPipeError, ConnectionResetError):
                return

        def log_message(self, format: str, *args: Any) -> None:
            """关闭 BaseHTTPRequestHandler 默认的逐请求 stderr 日志。"""
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            """使用 UTF-8 编码发送 JSON 响应。"""
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _send(self, status: int, content: bytes, content_type: str) -> None:
            """发送带长度、类型和禁用缓存头的完整 HTTP 响应。"""
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"cdex Web 已启动：http://{host}:{port}")
    try:
        server.serve_forever()
    finally:
        server.server_close()
        application.registry.close()


def _validate_workspace(value: str) -> Path:
    """解析工作区路径，并确保目标存在且为目录。"""
    if not value.strip():
        raise ValueError("workspace 不能为空")
    workspace = Path(value).expanduser().resolve()
    if not workspace.exists():
        raise ValueError(f"workspace 不存在: {workspace}")
    if not workspace.is_dir():
        raise ValueError(f"workspace 不是目录: {workspace}")
    return workspace


def _decode_process_output(value: bytes) -> str:
    """优先按 UTF-8、其次按 GB18030 解码子进程输出。"""
    for encoding in ("utf-8", "gb18030"):
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            continue
    return value.decode("utf-8", errors="replace")


def _web_progress_message(event: dict[str, Any]) -> str:
    """把引擎中性事件转换为浏览器可读的中文状态文本。"""
    event_type = event.get("type")
    tool = event.get("tool", "unknown")
    if event_type == "initializing":
        return "正在初始化工作区和执行沙箱"
    if event_type == "tool_start":
        return f"正在执行工具 {tool}"
    if event_type == "tool_end":
        return f"工具 {tool} 执行{'失败' if event.get('status') == 'failed' else '完成'}"
    if event_type == "agent":
        return "Agent 正在整理结果"
    if event_type == "sub_agent_start":
        return "sub_agent 开始执行"
    if event_type == "sub_agent_text":
        return f"sub_agent：{event.get('text', '')}"
    if event_type == "sub_agent_tool_start":
        return f"sub_agent 正在执行工具 {tool}"
    if event_type == "sub_agent_tool_end":
        return f"sub_agent 工具 {tool} 执行{'失败' if event.get('status') == 'failed' else '完成'}"
    if event_type == "sub_agent_end":
        return "sub_agent 执行结束"
    if event_type == "nested_start":
        return "代码工具开始执行"
    if event_type == "nested_model":
        return f"代码工具正在进行第 {event.get('call')} 次推理"
    if event_type == "nested_tool_start":
        return f"代码工具正在执行 {tool}"
    if event_type == "nested_tool_end":
        return f"代码工具中的 {tool} 执行{'失败' if event.get('status') == 'failed' else '完成'}"
    if event_type == "nested_end":
        return "代码工具执行结束"
    return "执行中"


def select_workspace() -> str:
    """在服务所在电脑弹出原生目录选择框。"""
    if sys.platform == "win32":
        script = """
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$owner = New-Object System.Windows.Forms.Form
$owner.Text = 'cdex 选择文件夹'
$owner.TopMost = $true
$owner.ShowInTaskbar = $true
$owner.Size = New-Object System.Drawing.Size(240, 80)
$owner.Show()
$owner.Activate()
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = '选择 cdex workspace'
$dialog.ShowNewFolderButton = $false
try {
    if ($dialog.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) {
        [Console]::Write($dialog.SelectedPath)
    }
} finally {
    $dialog.Dispose()
    $owner.Dispose()
}
"""
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=300,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or "无法打开 Windows 目录选择框")
        selected = completed.stdout.strip()
        return str(Path(selected).resolve()) if selected else ""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as error:
        raise RuntimeError("当前 Python 未安装 tkinter，无法打开目录选择框") from error
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        selected = filedialog.askdirectory(title="选择 cdex workspace", mustexist=True)
        return str(Path(selected).resolve()) if selected else ""
    finally:
        root.destroy()


WEB_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>cdex Web</title><style>
:root{color-scheme:dark;--bg:#181818;--panel:#1f1f1f;--line:#303030;--muted:#9da1a6;--blue:#0078d4}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#ddd;font:13px Segoe UI,system-ui;height:100vh;overflow:hidden}button,input,textarea{font:inherit;color:inherit}header{height:42px;display:flex;align-items:center;gap:8px;padding:6px 10px;background:#181818;border-bottom:1px solid var(--line)}header input{flex:1;min-width:120px;background:#252526;border:1px solid #3c3c3c;border-radius:3px;padding:6px 8px}.token-usage{width:190px;display:grid;grid-template-columns:1fr auto;gap:3px 8px;align-items:center;color:var(--muted);font-size:11px}.token-track{height:4px;background:#343434;overflow:hidden;grid-column:1}.token-fill{display:block;height:100%;width:0;background:#4ecb71;transition:width .2s ease}.token-value{grid-column:2;grid-row:1/3;min-width:42px;text-align:right;color:#ddd;font-variant-numeric:tabular-nums}.token-detail{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}button{border:0;border-radius:3px;background:var(--blue);padding:6px 12px;cursor:pointer}.workbench{height:calc(100vh - 42px);display:grid;grid-template-columns:240px minmax(360px,1fr) 380px}.explorer,.center,.agent-panel{min-width:0;min-height:0;border-right:1px solid var(--line)}.explorer{background:#181818;overflow:auto}.panel-title{height:35px;display:flex;align-items:center;padding:0 12px;color:#bbb;font-size:11px;text-transform:uppercase;border-bottom:1px solid var(--line)}.tree-list{list-style:none;margin:0;padding-left:15px}.tree-list.root{padding-left:4px}.tree-item{position:relative}.entry{width:100%;padding:4px 30px 4px 5px;background:transparent;text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.entry:hover{background:#2a2d2e}.tree-icon{display:inline-block;width:18px}.run{position:absolute;right:3px;top:1px;background:transparent;color:#4ecb71;font-size:15px;padding:2px 6px}.run:hover{background:#28382c}.center{display:grid;grid-template-rows:minmax(220px,2fr) minmax(140px,1fr);background:#1e1e1e}.editor,.terminal{min-height:0;display:grid;grid-template-rows:35px 1fr}.editor{border-bottom:1px solid var(--line)}.tab{padding:9px 12px;background:#252526;color:#ccc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.code,.terminal-output{margin:0;overflow:auto;padding:14px;font:13px/1.55 Consolas,monospace;white-space:pre;color:#d4d4d4}.terminal-output{background:#181818;white-space:pre-wrap}.agent-panel{display:grid;grid-template-rows:35px 1fr auto;background:#181818}.messages{overflow:auto;padding:12px;display:flex;flex-direction:column;gap:10px}.message{padding:10px;border-radius:6px;white-space:pre-wrap;line-height:1.5}.user{background:#25334d}.agent{background:#252526}.error{background:#482327}.chat-form{display:grid;grid-template-columns:1fr auto;gap:8px;padding:10px;border-top:1px solid var(--line)}textarea{min-height:76px;resize:vertical;background:#252526;border:1px solid #3c3c3c;border-radius:4px;padding:8px}@media(max-width:900px){.token-usage{width:130px}.token-detail{display:none}.workbench{grid-template-columns:200px 1fr}.agent-panel{position:fixed;right:0;top:42px;bottom:0;width:360px;box-shadow:-4px 0 16px #0008}}
.entry{padding-right:58px}.tree-action{position:absolute;top:1px;width:26px;height:24px;background:transparent;padding:0;font-size:15px}.run{right:29px}.delete{right:2px;color:#bbb}.tree-action:hover{background:#343434}.delete:hover{color:#f48771;background:#3b2426}
.agent-panel{grid-template-rows:35px minmax(0,1fr) 35px minmax(100px,1fr) auto}.loop-messages{border-top:1px solid var(--line)}
.approval{border:1px solid #d19a39;background:#332a1c}.approval-actions{display:flex;gap:8px;margin-top:10px}.approval-actions .deny{background:#7a3030}
</style></head><body><header><strong>cdex</strong><input id="workspace" readonly placeholder="请选择 Workspace"><div id="token-usage" class="token-usage" role="progressbar" aria-label="上下文 Token 使用量" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><div class="token-detail" id="token-detail">0 / 50000 tokens</div><div class="token-track"><span id="token-fill" class="token-fill"></span></div><strong id="token-value" class="token-value">0.0%</strong></div><button id="choose" type="button">选择文件夹</button></header><main class="workbench">
<aside class="explorer"><div class="panel-title">Explorer</div><ul id="tree" class="tree-list root"></ul></aside>
<section class="center"><div class="editor"><div id="file-tab" class="tab">未打开文件</div><pre id="code" class="code">从左侧资源管理器选择文件</pre></div><div class="terminal"><div class="panel-title">Terminal</div><pre id="terminal" class="terminal-output">等待运行程序…</pre></div></section>
<aside class="agent-panel"><div class="panel-title">Codex · <span id="agent-mode">自动判断模式</span></div><section id="messages" class="messages"></section><div class="panel-title">后台任务</div><section id="loop-messages" class="messages loop-messages"></section><form id="form" class="chat-form"><textarea id="message" placeholder="提问，或描述定时及目标任务，Ctrl+Enter 发送"></textarea><button>发送</button></form></aside>
</main><script>
const ws=document.querySelector('#workspace'),msg=document.querySelector('#message'),box=document.querySelector('#messages'),form=document.querySelector('#form'),choose=document.querySelector('#choose'),tree=document.querySelector('#tree'),code=document.querySelector('#code'),fileTab=document.querySelector('#file-tab'),terminal=document.querySelector('#terminal'),tokenUsage=document.querySelector('#token-usage'),tokenFill=document.querySelector('#token-fill'),tokenValue=document.querySelector('#token-value'),tokenDetail=document.querySelector('#token-detail'),agentMode=document.querySelector('#agent-mode');let currentFile='',treeRefreshing=false;ws.value=localStorage.getItem('cdex-workspace')||'';
function add(text,kind){const el=document.createElement('div');el.className='message '+kind;el.textContent=text;box.append(el);box.scrollTop=box.scrollHeight;return el}
async function showApproval(approval){const el=add(approval.title+'\\n'+approval.detail,'agent approval'),actions=document.createElement('div');actions.className='approval-actions';const allow=document.createElement('button'),allowAll=document.createElement('button'),deny=document.createElement('button');allow.textContent='允许一次';allowAll.textContent='本次全部允许';deny.textContent='拒绝';deny.className='deny';actions.append(allow,allowAll,deny);el.append(actions);const decide=async(approved,approve_all=false)=>{allow.disabled=allowAll.disabled=deny.disabled=true;try{const res=await fetch('/api/approval/resolve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace:ws.value,approval_id:approval.id,approved,approve_all})});const data=await res.json();if(!res.ok)throw new Error(data.error||'审批失败');actions.replaceChildren(document.createTextNode(approve_all?'本次请求已全部允许':approved?'已允许':'已拒绝'))}catch(e){allow.disabled=allowAll.disabled=deny.disabled=false;add(String(e),'error')}};allow.addEventListener('click',()=>decide(true));allowAll.addEventListener('click',()=>decide(true,true));deny.addEventListener('click',()=>decide(false))}
const loopBox=document.querySelector('#loop-messages');let loopCursor=0,loopWorkspace='',loopRefreshing=false;
function addLoop(text,kind='agent'){const el=document.createElement('div');el.className='message '+kind;el.textContent=text;loopBox.append(el);loopBox.scrollTop=loopBox.scrollHeight;return el}
async function refreshLoopEvents(){if(loopRefreshing)return;const workspace=ws.value.trim();if(!workspace)return;loopRefreshing=true;try{if(workspace!==loopWorkspace){loopWorkspace=workspace;loopCursor=0;loopBox.replaceChildren()}const res=await fetch('/api/loop/events',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace,since:loopCursor})});const data=await res.json();if(!res.ok)throw new Error(data.error||'后台任务读取失败');if(workspace!==ws.value.trim())return;for(const event of data.events){if(event.type==='goal_phase'){addLoop('第 '+event.attempt+' 次尝试：'+(event.phase==='reviewing'?'正在审核结果':'正在执行任务'));continue}if(event.type==='scheduled')addLoop('每 '+event.interval_seconds+' 秒执行：'+event.task);else if(event.type==='scheduled_progress')addLoop(event.task+'：'+(event.text||'执行中'));else if(event.type==='goal_started')addLoop('目标已启动：'+event.goal);else if(event.type==='goal_attempt')addLoop('开始第 '+event.attempt+'/'+event.max_attempts+' 次尝试：'+event.goal);else if(event.type==='goal_sub_agent')addLoop(event.text||'子任务执行中');else if(event.type==='goal_progress')addLoop('第 '+event.attempt+' 次尝试过程：'+(event.text||'执行中').slice(0,100));else if(event.type==='goal_result'){addLoop('第 '+event.attempt+' 次尝试'+(event.passed?'验证通过':'验证未通过')+'：'+event.goal+'\\n'+(event.answer||'')+(event.feedback?'\\n反馈：'+event.feedback:''));refreshTokenUsage().catch(()=>{})}else if(event.type==='goal_finished')addLoop('目标模式已结束：'+(event.status==='passed'?'目标已完成':event.status==='exhausted'?'已达到执行次数上限，目标未完成':'执行出错')+'（共 '+event.attempt+' 次尝试）',event.status==='passed'?'agent':'error');else if(event.type==='goal_error')addLoop((event.goal||'目标任务')+'\\n'+(event.error||'执行失败'),'error');else if(event.type==='stopped')addLoop('后台任务已停止');else if(event.type==='result')addLoop(event.task+'\\n'+(event.answer||'任务已完成'));else if(event.type==='error')addLoop(event.task+'\\n'+(event.error||'执行失败'),'error');else addLoop((event.task?event.task+'：':'')+(event.text||event.message||'后台任务状态已更新'))}loopCursor=data.next}finally{loopRefreshing=false}}
function renderTokenUsage(data){if(!data)return;const used=Number(data.used_tokens)||0,total=Number(data.total_tokens)||0,ratio=total>0?used/total:0,percent=ratio*100;tokenFill.style.width=Math.min(100,percent)+'%';tokenFill.style.background=ratio>=1?'#f48771':ratio>=Number(data.trigger_tokens||0)/Math.max(total,1)?'#dcdcaa':'#4ecb71';tokenValue.textContent=percent.toFixed(1)+'%';tokenDetail.textContent=used.toLocaleString()+' / '+total.toLocaleString()+' tokens';tokenUsage.setAttribute('aria-valuenow',String(Math.min(100,percent)));tokenUsage.title='压缩触发阈值: '+Number(data.trigger_tokens||0).toLocaleString()+' tokens'}
async function refreshTokenUsage(){if(!ws.value.trim())return;const res=await fetch('/api/context/usage',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace:ws.value})});const data=await res.json();if(!res.ok)throw new Error(data.error||'Token 使用量读取失败');renderTokenUsage(data)}
async function openFile(entry){try{const res=await fetch('/api/file/read',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace:ws.value,path:entry.path})});const data=await res.json();if(!res.ok)throw new Error(data.error||'文件读取失败');currentFile=data.path;fileTab.textContent=data.path;code.textContent=data.content}catch(e){add(String(e),'error')}}
async function runPython(entry){terminal.textContent='> python '+entry.path+'\\n运行中…';try{const res=await fetch('/api/run/python',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace:ws.value,path:entry.path})});const data=await res.json();if(!res.ok)throw new Error(data.error||'运行失败');terminal.textContent='> python '+entry.path+'\\n进程退出码: '+data.exit_code+(data.output?'\\n'+data.output:'')}catch(e){terminal.textContent=String(e)}}
async function deleteFile(entry){if(!confirm('确定永久删除 '+entry.path+'？'))return;try{const res=await fetch('/api/file/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace:ws.value,path:entry.path})});const data=await res.json();if(!res.ok)throw new Error(data.error||'删除失败');if(currentFile===entry.path){currentFile='';fileTab.textContent='未打开文件';code.textContent='从左侧资源管理器选择文件'}await refreshTree()}catch(e){add(String(e),'error')}}
function expandedPaths(){return new Set([...tree.querySelectorAll('li[data-path]')].filter(li=>{const ul=li.querySelector(':scope > ul');return ul&&!ul.hidden}).map(li=>li.dataset.path))}
async function loadTree(path='',target=tree,expanded=new Set()){const res=await fetch('/api/workspace/tree',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace:ws.value,path})});const data=await res.json();if(!res.ok)throw new Error(data.error||'目录读取失败');target.replaceChildren();for(const entry of data.entries){const li=document.createElement('li');li.className='tree-item';li.dataset.path=entry.path;const button=document.createElement('button');button.className='entry';button.title=entry.path;const icon=document.createElement('span');icon.className='tree-icon';icon.textContent=entry.type==='directory'?'▸':'·';button.append(icon,document.createTextNode(entry.name));li.append(button);target.append(li);if(entry.type==='directory'){button.addEventListener('click',async()=>{let children=li.querySelector(':scope > ul');if(children){children.hidden=!children.hidden;icon.textContent=children.hidden?'▸':'▾';return}children=document.createElement('ul');children.className='tree-list';li.append(children);icon.textContent='▾';try{await loadTree(entry.path,children)}catch(e){add(String(e),'error')}});if(expanded.has(entry.path)){const children=document.createElement('ul');children.className='tree-list';li.append(children);icon.textContent='▾';await loadTree(entry.path,children,expanded)}}else{button.addEventListener('click',()=>openFile(entry));if(entry.name.toLowerCase().endsWith('.py')){const run=document.createElement('button');run.className='tree-action run';run.title='使用本机 Python 运行';run.textContent='▶';run.addEventListener('click',e=>{e.stopPropagation();runPython(entry)});li.append(run)}const remove=document.createElement('button');remove.className='tree-action delete';remove.title='删除文件';remove.setAttribute('aria-label','删除 '+entry.name);remove.textContent='×';remove.addEventListener('click',e=>{e.stopPropagation();deleteFile(entry)});li.append(remove)}}}
async function refreshTree(){if(treeRefreshing||!ws.value.trim()||document.hidden)return;treeRefreshing=true;const expanded=expandedPaths();try{await loadTree('',tree,expanded)}finally{treeRefreshing=false}}
choose.addEventListener('click',async()=>{const label=choose.textContent;choose.disabled=true;choose.textContent='选择中…';try{const res=await fetch('/api/workspace/select',{method:'POST'});const data=await res.json();if(!res.ok)throw new Error(data.error||'选择失败');if(data.workspace){ws.value=data.workspace;localStorage.setItem('cdex-workspace',data.workspace);fileTab.textContent='未打开文件';code.textContent='从左侧资源管理器选择文件';terminal.textContent='等待运行程序…';await Promise.all([loadTree(),refreshTokenUsage()])}}catch(e){add(String(e),'error');alert(String(e))}finally{choose.disabled=false;choose.textContent=label}});
async function send(){
  const message=msg.value.trim(),workspace=ws.value.trim();
  if(!message)return;
  if(!workspace){add('请先选择 Workspace','error');return}
  add(message,'user');msg.value='';
  agentMode.textContent='判断中…';
  const status=add('正在连接…','agent'),button=form.querySelector('button');
  button.disabled=true;
  try{
    const res=await fetch('/api/chat/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workspace,message})});
    if(!res.ok||!res.body)throw new Error('无法建立执行进度连接');
    const reader=res.body.getReader(),decoder=new TextDecoder();
    let pending='',finished=false;
    while(!finished){
      const chunk=await reader.read();
      if(chunk.done)break;
      pending+=decoder.decode(chunk.value,{stream:true});
      const lines=pending.split('\\n');
      pending=lines.pop();
      for(const line of lines){
        if(!line.trim())continue;
        const event=JSON.parse(line);
        if(event.type==='mode'){
          agentMode.textContent={goal:'目标模式',loop:'定时模式',normal:'普通模式',stop:'停止任务',plan:'计划模式'}[event.mode]||'自动判断模式';
          status.textContent=agentMode.textContent;
          continue;
        }
        if(event.type==='done'){
          finished=true;
          status.remove();
          renderTokenUsage(event.token_usage);
          if(event.answer)add(event.answer,'agent');
          add('执行完毕','agent');
          break;
        }
        if(event.type==='approval_required'){
          status.textContent='等待用户批准';
          showApproval(event.approval);
          continue;
        }
        if(event.type==='scheduled'||event.type==='goal_started'||event.type==='stopped'){
          finished=true;
          status.remove();
          refreshLoopEvents().catch(e=>add(String(e),'error'));
          if(event.type==='stopped'&&!event.stopped)addLoop(event.message);
          break;
        }
        if(event.type==='error'){
          finished=true;
          status.className='message error';
          status.textContent=event.message;
          break;
        }
        if(event.source==='sub_agent'){
          add(event.message||'sub_agent 执行中…','agent');
        }else{
          status.textContent=event.message||'执行中…';
        }
        box.scrollTop=box.scrollHeight;
      }
    }
    if(finished)await reader.cancel();
    else{status.className='message error';status.textContent='执行连接已结束，但未收到完成状态'}
  }catch(e){status.className='message error';status.textContent=String(e)}
  finally{button.disabled=false;msg.focus();refreshTree().catch(e=>add(String(e),'error'))}
}
form.addEventListener('submit',e=>{e.preventDefault();send()});msg.addEventListener('keydown',e=>{if(e.ctrlKey&&e.key==='Enter')send()});if(ws.value){refreshTree().catch(e=>add(String(e),'error'));refreshTokenUsage().catch(e=>add(String(e),'error'));refreshLoopEvents().catch(()=>{})}setInterval(()=>refreshTree().catch(()=>{}),2000);setInterval(()=>refreshLoopEvents().catch(()=>{}),2000);document.addEventListener('visibilitychange',()=>{if(!document.hidden){refreshTree().catch(()=>{});refreshTokenUsage().catch(()=>{});refreshLoopEvents().catch(()=>{})}});
</script></body></html>"""
