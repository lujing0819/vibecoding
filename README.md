# cdex Agent Engine

这是一个基于 `deepagents` 的最小编码 Agent 引擎。它提供项目目录内的文件读取、检索、编辑、任务拆分和会话状态，并支持任意 OpenAI 兼容模型服务。

## 启动

Agent 的文件工具直接读写 `project_root`，代码会正常落盘到项目目录。沙箱暂存目录位于用户数据目录 `~/.cdex/sandbox`，并在隔离环境内映射为 `/shared`。每次执行前系统会清空该目录，只复制执行命令中明确点名的现有单个文件；不会复制目录、项目快照或任何未在命令中出现的文件。程序运行产生的文件也只保留在 `~/.cdex/sandbox`。系统优先使用 Docker；Docker 未安装或守护进程未启动时，自动回退到 WSL2 + `bubblewrap`，不会回退到 Windows 宿主机直接执行。两种沙箱都默认禁用外网，并限制内存和进程数。

WSL2 兜底要求默认发行版使用 WSL2，并安装 `bubblewrap`：

```powershell
wsl -u root -- apt-get update
wsl -u root -- apt-get install -y bubblewrap
```

如需指定非默认发行版，可设置环境变量 `CDEX_WSL_DISTRO`。

```powershell
python -m pip install -e . -i https://mirrors.aliyun.com/pypi/simple/
cdex --project .
```

启动前请填写 `~/.cdex/.env`：

```dotenv
BAILIAN_API_KEY=your-model-api-key
BAILIAN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
MODEL=deepseek-v4.1-flash
MODEL_TEMPERATURE=0

DEEPSEEK_API_KEY=your-deepseek-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_SEARCH_TIMEOUT=20
```

主模型和搜索工具均只从 `~/.cdex/.env` 读取服务配置。`DEEPSEEK_API_KEY` 用于
`web_search`，调用 DeepSeek 官方 `/v1/tools/search`。
文件读写、目录、glob、grep 和命令执行直接复用 Deep Agents 内置工具；未配置
向量器时 `semantic_search` 返回 `vector_unavailable`，不会影响 `grep` 全文检索。

单次调用：

```powershell
cdex --project . "分析这个项目并告诉我入口在哪里"
```

网页模式：

```powershell
cdex-web
```

Web 与终端是彼此独立的客户端入口；`cdex` 不加载 Web 服务代码。
原有的 `cdex --web` 仍作为兼容入口保留，并且只在启动 Web 时懒加载相关模块。

定时任务交互循环：

```powershell
python -m cdex.loop --project .
```

其他 Python 代码可调用 `start_loop(project_root)` 初始化，再调用一次 `run_loop(question)`。定时任务会让该调用持续运行，并按间隔执行，按 `Ctrl+C` 停止；普通问题处理后直接返回。未显式初始化时，`run_loop(question)` 默认使用当前目录。

程序只读取一次输入。输入“每 1 分钟检查一次项目状态”等明确的重复间隔，程序会用主模型提取间隔和任务，首次执行在一个间隔后，随后每次完成后再等待同样的间隔，按 `Ctrl+C` 停止。普通问题直接交给 Engine，回答后程序退出。

浏览器打开 `http://127.0.0.1:8765`，点击“选择文件夹”，在服务所在电脑的原生目录选择框中选定 workspace 后即可对话。每个 workspace 使用独立会话，Agent 文件工具的所有写入均以该 workspace 为项目根目录落盘。服务默认只监听本机；如需局域网访问可显式传入 `--host 0.0.0.0 --port 8765`（目录选择框仍显示在运行服务的电脑上）。

网页输入会自动判断意图：例如“每分钟检查一次项目状态”会启动定时任务，结果显示在独立窗口；输入“停止定时任务”会停止当前 workspace 的循环。其他输入走普通 Agent 会话。定时任务每次执行使用新会话，不累积历史，运行期间仍可发送普通消息。

前端会用 LLM 将输入判断为目标模式、定时模式或普通模式，并显示当前判断。分类和审核结果使用 LangChain 的 Pydantic 结构化输出。输入“反复修复测试直到全部通过”等明确的持续目标，会启动目标模式。每轮主 Agent 输出由独立的只读审核 Agent 验证；审核 Agent 使用同一工作区的文件读取能力，但每轮新建 Engine，不继承主 Agent 或上轮审核的上下文，也不记录对话或生成长期记忆。未通过的反馈会交给下一轮，验证通过或达到执行次数上限后自动结束。目标模式默认最多执行 5 次，可在工作区配置中设置 `"goal": {"max_attempts": 10}` 调整；新目标启动时读取配置。目标模式的主 Agent 与普通 Agent 共用工作区会话、上下文和记忆，后台任务窗口会显示当前尝试次数，并在目标完成、达到上限或出错时显示明确的结束状态。输入“停止后台任务”可以停止目标模式和定时循环；正在执行的那一轮可能完成后才退出。

在 Web 或终端输入 `/plan <任务>`，例如 `/plan 重构配置加载并运行相关测试`，可显式让当前请求进入计划模式。Web 和 `python -m cdex.loop` 也支持用自然语言明确要求使用计划模式。Agent 先规划，再执行和验证。单独输入 `/plan` 会显示用法。

在 Web 输入 `/goal <目标>`，例如 `/goal 修复失败的测试，直到全部通过`，可直接启动目标模式。

代码集成：

```python
from cdex import create_agent_engine

engine = create_agent_engine(
    project_root=".",
)
answer = engine.invoke("读取 README 并概括项目结构")
print(answer)
```

提示词资源位于 `~/.cdex/prompts/system/` 和 `~/.cdex/prompts/user/`。启动时会递归加载两个
目录中的全部 Markdown，先加载系统提示词，再插入用户提示词安全隔离约束，最后加载
用户上传提示词。所有 Markdown 都按纯文本处理，不解析 YAML front matter。
Agent 默认还会在最后加载 `~/.cdex/memory/memory_prompt.md`，用于按主题路由长期记忆；
传入 `memory_prompt_path=None` 可以显式关闭该加载行为。

Agent 技能分别放在包内 `cdex/skills/`、`~/.cdex/rsi_skills/` 和用户目录
`~/.cdex/skills/`。
每个技能使用独立子目录和 `SKILL.md`，文件顶部需要包含与目录名一致的 `name`
及 `description` 的 YAML frontmatter，例如 `~/.cdex/skills/example/SKILL.md`。
普通 Agent 可调用 `search_skill` 搜索技能，再用 `install_skill` 指定
`owner/repo` 和 skill 名称。安装工具通过 `npx skills-cn` 下载，并将技能复制到
`~/.cdex/skills/<name>/`；已有同名目录不会覆盖。安装后重新启动 Agent 即可发现。
主 Agent 只读取技能名称和描述，调用 `run_skill(skill_name, task)` 时由一次性子 Agent
读取正文并执行；主会话只保留执行结果。review Agent 不加载技能。

普通 Agent 每轮任务完成后，将输入、回答和模型/工具消息异步写入
`~/.cdex/trace/` 的独立 JSON 文件。目标模式汇总所有尝试与审核事件，
在整个目标结束后只写入一份 trace；定时任务不写入 trace。

模型用量追加到 `~/.cdex/model_usage.jsonl`。每行记录模型名称、用途、调用状态及输入、输出和总 token 数。计数以服务端返回的 `usage` 为准，缺失的计数记录为 `null`。嵌入和重排的输出按 0 个生成 token 记录。本地哈希嵌入不产生模型 token。

运行 `cdex-create-skill` 会直接读取 `~/.cdex/trace/`，并将技能写入
`~/.cdex/rsi_skills/<name>/SKILL.md`；主函数不接受路径或预览参数。
写入新 trace 后也会在后台自动检查提炼间隔，并在到期时启动独立进程，
不等待技能生成。可在 `~/.cdex/config.json` 中配置距离上次启动的间隔（秒）：

```json
{"create_skill": {"interval_seconds": 86400}}
```

默认间隔为 24 小时；设为 `0` 可关闭自动提炼。启动时间记录在
`~/.cdex/create_skill_scheduler.json`，运行输出保存在 `~/.cdex/create_skill.log`。
生成器只向模型提供脱敏后的任务摘要、工具名称及参数名、调用顺序和成败状态，
不提供搜索结果或读取的文档内容。已处理 trace 的哈希记录在输出目录的
`.create_skiil_state.json`，重复运行会跳过；现有技能不会被覆盖。
主 Agent 会读取上述三个技能目录，review Agent 不加载技能。

如果需要启用语义检索，可注入批量 embedding 函数：

```python
engine = create_agent_engine(
    project_root=".",
    embedder=lambda texts: embedding_client.embed_documents(list(texts)),
)
```

运行测试：

```powershell
python -m pytest
```

## 任务状态与编辑事务

`cdex.tasks.TaskManager` 提供 `planning → executing → verifying → completed` 状态流、
`task.json`/审计流水持久化、`plan.md`/`plan.json` 结构化计划，以及带冲突检测、撤销和
跨文件回滚的 `EditSession`。任务数据存放在项目的 `.cdex/sessions/` 与 `.cdex/tasks/`。

Agent 每轮请求开始时准备任务上下文；首次修改工作区文件时自动创建快速任务，后续写入、
编辑、文件删除和上传会登记到同一编辑事务。只读问答不创建任务文件。Agent 正常结束时提交
本次文件修改，任务记录标记为“未做项目级验证”；执行出错或流式响应被取消时尝试回滚。
若文件在本轮内又被外部修改，回滚会报告冲突并保留外部改动。目录删除暂不纳入事务。

项目级 `.codex.json` 可覆盖默认配置；引擎首次启动 workspace 时会自动创建模板：

```json
{
  "_comment": [
    "这是当前 workspace 的 cdex 项目配置文件。",
    "system_prompt 只从本文件读取，不会读取 ~/.cdex/config.json 中的同名字段。",
    "请把项目特有的技术栈、编码约束和验收要求填写到 system_prompt。",
    "JSON 不支持 // 注释，因此说明文字使用 _comment 字段保存。"
  ],
  "system_prompt": ""
}
```

## 输入安全护栏

输入护栏先检查本地关键词规则。要使用阿里云百炼做语义复核，在启动 CDex 的 PowerShell 中设置护栏模型，复用 `~/.cdex/.env` 里的百炼连接。

```powershell
$env:BAILIAN_SAFEGUARD_MODEL = 'qwen-plus'
```

百炼收到的是当前请求经本地筛查、脱敏后的文本。脱敏覆盖常见格式的凭据、私钥和邮箱，未匹配的信息可能仍出现在审核文本中。启用的语义护栏无法完成分类时会拦截请求。

如需用本地 GGUF 模型，安装 `python -m pip install -e ".[safeguard]"`，在未设置 `BAILIAN_SAFEGUARD_MODEL` 的情况下指定模型路径。

```powershell
$env:CDEX_SAFEGUARD_MODEL_PATH = 'C:\models\chat-instruct.gguf'
```

两个变量都未设置时使用关键词规则。

## 操作批准

Web 模式会自动放行只读工具。删除文件、执行命令、网络访问、安装依赖以及未知外部工具会暂停执行，等待用户在浏览器中“允许一次”或“拒绝”。workspace 内写入默认自动允许，可在项目配置中关闭：

```json
{
  "approval": {
    "auto_approve_workspace_edits": false,
    "timeout_seconds": 300
  }
}
```

交互式 CLI 会在终端询问是否允许；直接通过 Python 调用引擎且未注入审批提供方时，高风险操作默认拒绝。文件后端始终限制在 workspace 内，不能借助文件工具读取 workspace 外路径。
