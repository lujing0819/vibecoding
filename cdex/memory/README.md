# Agent Memory 使用说明

本项目从独立的 `memory.db` 中提取长期记忆，将零散记忆整理成 Markdown Wiki，并在闲时进行事实核验和重复主题合并。

## 环境准备

安装依赖：

```powershell
pip install openai
```

在项目根目录的 `.env` 中配置模型：

```dotenv
BAILIAN_API_KEY=your-api-key
BAILIAN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
MODEL=your-model-name
```

所有命令均可在项目根目录执行。

## 一、频繁调用

高频任务负责读取新对话、生成碎片记忆并更新 Wiki 网络。Agent 每轮完整回答后会通知
`MemoryScheduler`；没有正在运行的记忆任务时，它会启动独立后台 Worker，并严格按照以下顺序执行：

```text
personalize_memory_prompt.py（每 10 轮完整问答更新一次）
        ↓
generate_memory.py
        ↓
build_memory_wiki_graph.py
        ↓（距离上次维护至少 1 小时，且 Notes 或 Graph 有变化）
audit_memory_graph.py
        ↓
merge_memory_graph.py
```

### 1. 生成碎片记忆

个性化提示词保存在 `~/.cdex/personalized_memory_prompt.md`，首次运行会创建基础版本。
每完成 10 轮用户与 Agent 的完整问答，Worker 使用最近 10 轮交互和
`~/.cdex/prompts/user/` 中的个性化提示词更新该文件。它只补充近期行为习惯、
记忆筛选标准和重要性权重；生成 Notes 时与项目的 `extract_memory_info.md` 拼接使用。
更新进度保存在 `~/.cdex/personalized_memory_prompt_state.json`。更新失败时继续使用上一版。

```powershell
python generate_memory.py
```

该脚本会：

- 从 `memory.db` 读取新的用户、工具和助手文本；
- 使用 `cdex/memory/extract_memory_info.md` 提取长期记忆；
- 将记忆写入 `memory/notes`；
- 在 `memory/state.json` 记录数据库读取终点；
- 再次运行时只读取终点之后的新数据。

### 2. 更新 Wiki 网络

必须在 `generate_memory.py` 完成后运行：

```powershell
python build_memory_wiki_graph.py
```

该脚本会：

- 按文件修改时间读取尚未处理的 `memory/notes/*.md`；
- 将零散记忆归纳为 `memory/graph/*.md`；
- 更新供 Agent 使用的 `memory/memory_prompt.md`；
- 在 `memory/graph/.processed_notes.json` 记录已经处理的 Notes；
- 已处理且未变化的 Notes 不会再次提交给模型。

默认每次处理 20 个 Notes。可调整单次处理数量：

```powershell
python build_memory_wiki_graph.py --batch-size 50
```

如果待处理 Notes 超过单次批量，需要重复运行该脚本，直到输出中的 `pending_count` 为 `0`。

一般无需手工执行。需要立即处理所有新增对话时运行：

```powershell
cdex-memory-high
```

调度器会检查跨进程锁，已有任务运行时跳过；Worker 自身也会获取同一把锁，避免并发启动时
同时处理记忆。只有记忆提取成功后才执行 Wiki 更新，并循环构建直到
`pending_count` 为 `0`。每次 Worker 完成高频处理后，只有距离上次维护至少 1 小时且
`notes/*.md` 或 `graph/*.md` 的文件名或内容发生变化，才依次执行 `audit_memory_graph.py` 和
`merge_memory_graph.py`。维护后的内容指纹与执行时间保存在 `memory/maintenance_state.json`；
两者共用跨进程锁，避免同时修改 Graph。运行日志保存在 `memory/worker.log`。

## 二、非频繁调用

闲时维护任务用于核验事实和整理重复 Wiki。它们会调用模型读取较多内容，建议在数据库和 Graph 没有高频写入时运行。

推荐顺序：

```text
audit_memory_graph.py
        ↓
merge_memory_graph.py
```

### 1. 核验 Graph 与数据库原文

先预览核验结果，不修改文件：

```powershell
python audit_memory_graph.py --dry-run
```

确认后执行修正：

```powershell
python audit_memory_graph.py
```

该脚本会：

- 逐个检查 `memory/graph/*.md`；
- 从 Graph 引用定位 `memory/notes`；
- 根据 Notes 的时间信息回查 `memory.db` 原始对话；
- 按“数据库原文 > Notes > Graph”的优先级核验；
- 仅修正明确矛盾、过度推断或来源不支持的内容；
- 在 `memory/graph/.audit_state.json` 保存核验状态；
- 自动跳过内容未变化且已经核验的文件。

强制重新核验全部 Wiki：

```powershell
python audit_memory_graph.py --force
```

### 2. 合并重复或边界重叠的 Wiki

先查看候选组和合并判断，不写入或删除文件：

```powershell
python merge_memory_graph.py --dry-run
```

确认后执行合并：

```powershell
python merge_memory_graph.py
```

该脚本会：

- 读取 `memory/memory_prompt.md`，找出可能重复的 Graph 文件组；
- 读取候选文件全文，二次判断是否确实需要合并；
- 需要合并时先生成并写入新的 Graph 文件；
- 新文件成功写入后删除被合并的旧文件；
- 没有必要合并的候选组会被跳过；
- 发生合并后重新生成 `memory/memory_prompt.md`。

### 推荐调用频次

| 维护任务 | 建议频次 |
|---|---|
| 数据库事实核验 | 每周一次，或大量生成 Wiki 后执行 |
| 重复 Wiki 合并 | 每周或每月一次，或 Graph 文件明显增多时执行 |

预览核验与合并结果（默认不修改文件）：

```powershell
cdex-memory-maintenance
```

确认预览结果后正式执行：

```powershell
cdex-memory-maintenance --apply
```

由于合并任务会删除已经被新文档替代的旧 Graph 文件，正式执行前建议先运行 `--dry-run` 检查候选结果。

## 目录说明

```text
memory/
├── memory.db                     # Agent 专用原始对话数据库
├── state.json                    # 数据库增量读取终点
├── memory_prompt.md              # 注入 Agent 的记忆路由提示词
├── notes/                        # LLM 提取的碎片记忆
└── graph/
    ├── *.md                      # 结构化 Wiki 记忆
    ├── .processed_notes.json     # 已进入 Graph 的 Notes
    ├── .audit_state.json         # Graph 事实核验状态
    └── agent_memory_summary.md   # Wiki 网络摘要
```
