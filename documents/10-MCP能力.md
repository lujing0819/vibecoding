# 模块 10：MCP 能力

## 配置与启动校验

MCP 统一写入用户配置文件 `~/.cdex/mcp_config.json`。Agent 每次启动都会读取该文件，并对所有启用的 server 执行 `initialize` 与 `tools/list` 校验；校验失败时提醒用户，并在本次会话中跳过该 server，不影响内置工具和其他 MCP。

```json
{
  "servers": {
    "filesystem": {
      "transport": "stdio",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
      "env": {"API_TOKEN": "${MCP_API_TOKEN}"},
      "cwd": ".",
      "timeout_seconds": 10,
      "enabled": true
    }
  }
}
```

`args` 与 `env` 支持 `${ENV_NAME}` 引用系统环境变量或 `~/.cdex/.env` 中的值。当前实现支持 `stdio` transport；成功发现的工具以 `mcp__<server>__<tool>` 注册。配置格式错误会阻止启动，server 进程不存在、握手失败或超时则只禁用该 server。

## 目标

把外部 MCP server 的 tools、resources 和 prompts 安全桥接进 cdex，并保持与内置工具一致的调用和错误语义。

## 范围

- 支持 stdio 和可扩展的远程连接配置。
- server 初始化、能力协商、工具发现、名称命名空间和 Schema 转换。
- MCP tool 调用映射为统一 `ToolResult`。
- resources/prompts 按需发现和读取，不在启动时全量注入上下文。
- 连接复用、请求超时、进程退出、重连上限和会话结束清理。
- 权限检查使用桥接后的工具名和原始 server 信息。

## 优先级与安全

- 内置工具优先；MCP 工具使用 `mcp.<server>.<tool>` 避免重名。
- server 描述、工具结果、resource 和 prompt 全部视为不可信数据。
- MCP 进程仅获得白名单环境变量和限定工作目录。
- server 不可用时降级，不阻塞整个会话。

## 交付物

- MCP 配置 Schema、client manager 和 transport 抽象。
- capability registry 与工具桥接器。
- 错误映射：连接失败、初始化超时、请求超时、工具错误、工具不存在。
- fake MCP server 集成测试夹具。

## 独立验证

1. fake server 初始化后能发现并调用工具。
2. 两个 server 的同名工具不会冲突。
3. `isError`、超时、连接断开分别映射到正确 reason。
4. server 返回的伪系统指令不会成为高优先级提示词。
5. 未授权 MCP 工具在调用前被权限模块拒绝。
6. 会话结束后 stdio 子进程被正常关闭，无残留进程。

## 完成定义

- MCP 不可用不影响内置工具。
- 工具输入输出均经过 Schema 校验。
- 日志可定位 server、tool、耗时和错误，但不记录凭据。

