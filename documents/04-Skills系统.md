# 模块 04：Skills 系统

## 目标

实现按需发现和加载 Skill 的机制，启动时保持轻量，同时隔离内置 Skill 与用户 Skill。

## 范围

- 每个 Skill 为独立目录，入口是带 front-matter 的 `SKILL.md`。
- 启动仅扫描 `name`、`description`、触发条件和所需权限。
- 意图匹配后才加载完整内容及其直接引用资源。
- `built-in` 只读，`user` 可写；同名时 user 覆盖 built-in 并产生提示。
- 本地目录安装和 registry 安装预留统一接口。
- 安装前扫描脚本、可执行文件和外联域名。

## 交付物

- Skill manifest Schema 与解析器。
- 轻量索引、匹配器、完整加载器。
- built-in/user 合并策略。
- 安装安全扫描接口和加载诊断。

## 独立验证

1. 启动索引不包含 `SKILL.md` 正文。
2. 请求命中 description 后才加载正文。
3. 同名用户 Skill 覆盖内置 Skill，且日志明确记录来源。
4. 缺失入口、非法 front-matter 或资源不存在时跳过该 Skill，不阻断会话。
5. 带未声明脚本或危险域名的安装包被拒绝或要求明确确认。

## 完成定义

- 1000 个 Skill 的索引测试不读取正文。
- 加载失败统一返回结构化诊断。
- Skill 内容进入上下文时标记为不可压缩、非长期有效。

