"""管理 MCP stdio 客户端连接、请求响应和工具动态注册。"""

from __future__ import annotations

import json
import asyncio
from contextlib import AsyncExitStack
from datetime import timedelta
import os
import queue
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import create_model
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from cdex.config import MCPConfig, MCPServerConfig
from cdex.tools.contracts import result


class MCPConnectionError(RuntimeError):
    """表示 MCPConnectionError 对应的领域错误。"""
    pass


class StdioMCPClient:
    """封装 StdioMCPClient 相关状态与操作。"""
    def __init__(self, name: str, config: MCPServerConfig) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.name = name
        self.config = config
        self._process: subprocess.Popen[str] | None = None
        self._responses: queue.Queue[dict[str, Any]] = queue.Queue()
        self._next_id = 0

    def connect(self) -> list[dict[str, Any]]:
        """实现 connect 对应的内部处理逻辑。"""
        process_env = os.environ.copy()
        process_env.update(self.config.env)
        try:
            self._process = subprocess.Popen(
                [self.config.command or "", *self.config.args],
                cwd=self.config.cwd,
                env=process_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as error:
            raise MCPConnectionError(str(error)) from error
        threading.Thread(target=self._read_responses, daemon=True).start()
        self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "cdex", "version": "0.1.0"},
            },
        )
        self.notify("notifications/initialized", {})
        response = self.request("tools/list", {})
        tools = response.get("tools", [])
        if not isinstance(tools, list):
            raise MCPConnectionError("tools/list 返回了无效结果")
        return [tool for tool in tools if isinstance(tool, dict) and isinstance(tool.get("name"), str)]

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """实现 request 对应的内部处理逻辑。"""
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        try:
            while True:
                response = self._responses.get(timeout=self.config.timeout_seconds)
                if response.get("id") == request_id:
                    break
        except queue.Empty as error:
            raise MCPConnectionError(f"{method} 超时") from error
        if "error" in response:
            raise MCPConnectionError(str(response["error"]))
        result_value = response.get("result", {})
        return result_value if isinstance(result_value, dict) else {}

    def notify(self, method: str, params: dict[str, Any]) -> None:
        """实现 notify 对应的内部处理逻辑。"""
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def call_tool(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """实现 call_tool 对应的内部处理逻辑。"""
        return self.request("tools/call", {"name": tool, "arguments": arguments})

    def close(self) -> None:
        """释放当前对象持有的资源。"""
        if self._process is None:
            return
        if self._process.stdin:
            self._process.stdin.close()
        try:
            self._process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self._process.terminate()
        self._process = None

    def _send(self, payload: dict[str, Any]) -> None:
        """实现 send 对应的内部处理逻辑。"""
        if self._process is None or self._process.stdin is None or self._process.poll() is not None:
            raise MCPConnectionError("MCP server 未运行")
        self._process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._process.stdin.flush()

    def _read_responses(self) -> None:
        """读取、校验并返回目标内容。"""
        if self._process is None or self._process.stdout is None:
            return
        for line in self._process.stdout:
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and "id" in payload:
                self._responses.put(payload)


class HttpMCPClient:
    """使用官方 MCP Streamable HTTP 客户端访问远程 MCP Server。"""

    def __init__(self, name: str, config: MCPServerConfig) -> None:
        self.name = name
        self.config = config

    def connect(self) -> list[dict[str, Any]]:
        """初始化远程会话并读取工具定义。"""
        return asyncio.run(self._list_tools())

    def call_tool(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """在独立远程会话中调用工具并转换为现有字典协议。"""
        return asyncio.run(self._call_tool(tool, arguments))

    def close(self) -> None:
        """HTTP 会话按请求创建，本对象没有常驻资源。"""

    async def _list_tools(self) -> list[dict[str, Any]]:
        async with self._session() as session:
            response = await session.list_tools()
            return [tool.model_dump(mode="json", by_alias=True) for tool in response.tools]

    async def _call_tool(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with self._session() as session:
            response = await session.call_tool(
                tool,
                arguments,
                read_timeout_seconds=timedelta(seconds=self.config.timeout_seconds),
            )
            return response.model_dump(mode="json", by_alias=True)

    def _session(self):
        """创建完成 initialize 的异步 MCP 会话上下文。"""
        return _HttpSessionContext(self.config)


class _HttpSessionContext:
    """组合 httpx、streamable transport 和 ClientSession 三层生命周期。"""

    def __init__(self, config: MCPServerConfig) -> None:
        self.config = config
        self._stack: AsyncExitStack | None = None

    async def __aenter__(self) -> ClientSession:
        self._stack = AsyncExitStack()
        try:
            http = await self._stack.enter_async_context(httpx.AsyncClient(
                headers=self.config.headers,
                timeout=self.config.timeout_seconds,
            ))
            read_stream, write_stream, _ = await self._stack.enter_async_context(
                streamable_http_client(self.config.url or "", http_client=http)
            )
            session = await self._stack.enter_async_context(ClientSession(
                read_stream,
                write_stream,
                read_timeout_seconds=timedelta(seconds=self.config.timeout_seconds),
            ))
            await session.initialize()
            return session
        except BaseException:
            await self._stack.aclose()
            self._stack = None
            raise

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if self._stack is not None:
            await self._stack.aclose()
            self._stack = None


@dataclass(slots=True)
class MCPStartupResult:
    """定义 MCPStartupResult 的结构化数据契约。"""
    tools: list[BaseTool]
    warnings: list[str]


class MCPManager:
    """封装 MCPManager 相关状态与操作。"""
    def __init__(self, config: MCPConfig) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.config = config
        self._clients: list[Any] = []

    def start(self) -> MCPStartupResult:
        """启动流程并初始化所需状态。"""
        tools: list[BaseTool] = []
        warnings: list[str] = list(self.config.warnings)
        for warning in warnings:
            print(f"MCP 配置错误: {warning}", file=sys.stderr, flush=True)
        for server_name, server_config in self.config.servers.items():
            if not server_config.enabled:
                continue
            client = (
                StdioMCPClient(server_name, server_config)
                if server_config.transport == "stdio"
                else HttpMCPClient(server_name, server_config)
            )
            try:
                definitions = client.connect()
            except BaseException as error:
                client.close()
                warning = (
                    f"MCP server {server_name} 不可用，本次启动不使用该 MCP："
                    f"{_exception_message(error)}"
                )
                warnings.append(warning)
                print(warning, file=sys.stderr, flush=True)
                continue
            self._clients.append(client)
            tools.extend(self._build_tools(server_name, client, definitions))
        return MCPStartupResult(tools=tools, warnings=warnings)

    def close(self) -> None:
        """释放当前对象持有的资源。"""
        for client in self._clients:
            client.close()
        self._clients.clear()

    def _build_tools(
        self,
        server_name: str,
        client: Any,
        definitions: list[dict[str, Any]],
    ) -> list[BaseTool]:
        """构建并返回目标结构。"""
        return [self._build_tool(server_name, client, definition) for definition in definitions]

    @staticmethod
    def _build_tool(
        server_name: str,
        client: Any,
        definition: dict[str, Any],
    ) -> BaseTool:
        """构建并返回目标结构。"""
        tool_name = str(definition["name"])
        schema = definition.get("inputSchema", {})
        fields: dict[str, tuple[type[Any], Any]] = {}
        required = set(schema.get("required", [])) if isinstance(schema, dict) else set()
        properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
        if isinstance(properties, dict):
            for field_name in properties:
                fields[field_name] = (Any, ... if field_name in required else None)
        args_schema = create_model(f"MCP_{server_name}_{tool_name}_Input", **fields)

        def invoke_mcp(**arguments: Any) -> dict[str, Any]:
            """执行一次调用并返回结果。"""
            try:
                response = client.call_tool(tool_name, arguments)
            except MCPConnectionError as error:
                return result(status="unavailable", reason="mcp_connection_failed", detail={"message": str(error)})
            if response.get("isError"):
                return result(status="failed", reason="mcp_tool_error", detail={"content": response.get("content", [])})
            return result(status="ok", detail={"content": response.get("content", [])})

        return StructuredTool.from_function(
            func=invoke_mcp,
            name=f"mcp__{server_name}__{tool_name}",
            description=f"[mcp:{server_name}] {definition.get('description', tool_name)}",
            args_schema=args_schema,
        )


def preflight_remote_mcp(config: MCPConfig) -> list[str]:
    """启动 Web 前校验远程 MCP；失败只返回并打印 warning，不阻止服务启动。"""
    remote_servers = {
        name: server
        for name, server in config.servers.items()
        if server.enabled and server.transport == "streamable_http"
    }
    preflight_config = MCPConfig(
        servers=remote_servers,
        warnings=config.warnings,
    )
    manager = MCPManager(preflight_config)
    try:
        return manager.start().warnings
    finally:
        manager.close()


def _exception_message(error: BaseException) -> str:
    """递归展开异常组，优先返回最具体的远程连接错误。"""
    nested = getattr(error, "exceptions", None)
    if nested:
        messages = [_exception_message(item) for item in nested]
        return "; ".join(message for message in messages if message)
    return str(error)
