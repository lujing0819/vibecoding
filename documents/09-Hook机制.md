# 模块 09：Hook 机制

## 目标

提供工具级和任务级生命周期扩展点，在不破坏权限边界和主流程一致性的前提下运行用户脚本。

## 执行顺序

工具流程：权限预检查 -> `PreToolUse` -> 必要时用户确认 -> 工具执行 -> `PostToolUse` -> 返回结果。

任务事件：`TaskStart`、`PlanReady`、`EditSessionCommit`、`EditSessionRollback`、`TaskEnd`。其他事件包括 `PreCompact` 和 `SessionEnd`。

## 关键规则

- Hook 通过 stdin 接收 JSON，通过 stdout 返回 JSON；禁止把工具输入拼进命令行。
- `PreToolUse` 返回 `allow | ask | deny`，任何 deny 立即停止。
- Hook 的 allow 不能覆盖权限模块已给出的 deny。
- Pre Hook 非 JSON、异常或超时均 fail closed。
- Post Hook 失败只记录，不回滚已经完成的工具动作。
- `PreCompact` 失败则取消本次压缩；`SessionEnd` 不得无限阻塞退出。
- Hook 输出属于不可信数据，环境变量采用白名单且不注入 API key。

## 交付物

- Hook 配置 Schema、事件模型和 runner。
- matcher、超时、取消和多 Hook 顺序执行。
- stdout JSON 校验和统一错误映射。
- 安全环境构造与审计日志。

## 独立验证

1. 多个 Pre Hook 按配置顺序运行，首个 deny 后后续不再执行。
2. 超时、崩溃和非法 JSON 均拒绝工具并返回明确 reason。
3. Post Hook 失败不改变原工具结果。
4. Hook 无法读取未在白名单中的密钥环境变量。
5. 参数包含 shell 元字符时仍通过 stdin 原样传输，不发生注入。
6. SessionEnd 超时后进程可以退出且留下诊断日志。

## 完成定义

- 所有事件均有输入 Schema 和超时策略。
- 权限、Hook、用户确认的组合顺序通过集成测试。
- 外部 Hook 首次启用需要明确确认。

