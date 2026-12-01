# cdex Agent Engine

这是一个基于 `deepagents` 的最小编码 Agent 引擎。它提供项目目录内的文件读取、检索、编辑、任务拆分和会话状态，并支持任意 OpenAI 兼容模型服务。

## 启动

Agent 的文件工具直接读写 `project_root`，代码会正常落盘到项目目录。Docker 的宿主目录硬编码为本机 `cdex/sandbox`，并挂载到容器 `/shared`。每次执行前系统会清空该目录，只复制执行命令中明确点名的现有单个文件；不会复制目录、项目快照或任何未在命令中出现的文件。程序运行产生的文件也只保留在 `cdex/sandbox`。容器默认禁用外网，并限制为 1 CPU、512 MB 内存和 128 个进程。Docker 不可用时不会回退到宿主机执行，Agent 退出时自动销毁容器。

```powershell
python -m pip install -e .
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
cdex --web
```

浏览器打开 `http://127.0.0.1:8765`，点击“选择文件夹”，在服务所在电脑的原生目录选择框中选定 workspace 后即可对话。每个 workspace 使用独立会话，Agent 文件工具的所有写入均以该 workspace 为项目根目录落盘。服务默认只监听本机；如需局域网访问可显式传入 `--host 0.0.0.0 --port 8765`（目录选择框仍显示在运行服务的电脑上）。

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
