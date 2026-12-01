import sys

from cdex.config import MCPConfig, MCPServerConfig
from cdex.mcp import MCPManager, preflight_remote_mcp


def test_mcp_manager_validates_server_and_registers_tools(tmp_path):
    server = tmp_path / "fake_mcp.py"
    server.write_text(
        '''
import json, sys
for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    method = message["method"]
    if method == "initialize":
        value = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "fake", "version": "1"}}
    elif method == "tools/list":
        value = {"tools": [{"name": "echo", "description": "echo text", "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}]}
    else:
        value = {"content": [{"type": "text", "text": message["params"]["arguments"]["text"]}]}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": value}), flush=True)
''',
        encoding="utf-8",
    )
    manager = MCPManager(MCPConfig(servers={
        "demo": MCPServerConfig(
            command=sys.executable,
            args=(str(server),),
            cwd=tmp_path,
            timeout_seconds=2,
        )
    }))

    startup = manager.start()
    try:
        assert startup.warnings == []
        assert [tool.name for tool in startup.tools] == ["mcp__demo__echo"]
        output = startup.tools[0].invoke({"text": "hello"})
        assert output["status"] == "ok"
        assert output["detail"]["content"][0]["text"] == "hello"
    finally:
        manager.close()


def test_mcp_manager_skips_unavailable_server(tmp_path, capsys):
    manager = MCPManager(MCPConfig(servers={
        "missing": MCPServerConfig(
            command=str(tmp_path / "not-found"),
            cwd=tmp_path,
            timeout_seconds=0.1,
        )
    }))

    startup = manager.start()

    assert startup.tools == []
    assert len(startup.warnings) == 1
    assert "missing 不可用" in startup.warnings[0]
    assert "本次启动不使用该 MCP" in startup.warnings[0]
    assert "missing 不可用" in capsys.readouterr().err


def test_mcp_manager_prints_config_warnings_and_still_starts(capsys):
    manager = MCPManager(MCPConfig(warnings=("weather 配置缺少 url",)))

    startup = manager.start()

    assert startup.tools == []
    assert startup.warnings == ["weather 配置缺少 url"]
    assert "MCP 配置错误: weather 配置缺少 url" in capsys.readouterr().err


def test_remote_preflight_skips_stdio_servers(monkeypatch):
    captured = {}

    def fake_start(self):
        captured["servers"] = tuple(self.config.servers)
        return type("Startup", (), {"warnings": ["remote failed"]})()

    monkeypatch.setattr(MCPManager, "start", fake_start)
    warnings = preflight_remote_mcp(MCPConfig(servers={
        "local": MCPServerConfig(command="python"),
        "weather": MCPServerConfig(
            transport="streamable_http",
            url="https://example.test/mcp",
        ),
    }))

    assert captured["servers"] == ("weather",)
    assert warnings == ["remote failed"]
