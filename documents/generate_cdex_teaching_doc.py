from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "documents" / "cdex项目技术教学文档.docx"


def set_font(run, size=10.5, bold=False, color=None, name="宋体"):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def add_page_number(paragraph):
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("第 ")
    set_font(run, 9, color=(100, 100, 100))
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    run._r.append(field)
    run = paragraph.add_run(" 页")
    set_font(run, 9, color=(100, 100, 100))


def add_toc(paragraph):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = 'TOC \\o "1-3" \\h \\z \\u'
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "打开 Word 后右键此处并选择“更新域”，即可生成目录。"
    separate.append(text)
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instruction, separate, end])


def shade(cell, color):
    properties = cell._tc.get_or_add_tcPr()
    fill = OxmlElement("w:shd")
    fill.set(qn("w:fill"), color)
    properties.append(fill)


def add_table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for index, header in enumerate(headers):
        cell = table.rows[0].cells[index]
        shade(cell, "1F4E78")
        run = cell.paragraphs[0].add_run(header)
        set_font(run, 9.5, True, (255, 255, 255))
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            if widths:
                cells[index].width = Cm(widths[index])
            run = cells[index].paragraphs[0].add_run(str(value))
            set_font(run, 9)
    doc.add_paragraph()


def paragraph(doc, text, bold_prefix=None):
    item = doc.add_paragraph()
    item.paragraph_format.first_line_indent = Cm(0.74)
    item.paragraph_format.line_spacing = 1.5
    item.paragraph_format.space_after = Pt(5)
    if bold_prefix and text.startswith(bold_prefix):
        first = item.add_run(bold_prefix)
        set_font(first, 10.5, True)
        rest = item.add_run(text[len(bold_prefix):])
        set_font(rest)
    else:
        run = item.add_run(text)
        set_font(run)
    return item


def bullet(doc, text):
    item = doc.add_paragraph(style="List Bullet")
    item.paragraph_format.line_spacing = 1.35
    run = item.add_run(text)
    set_font(run)


def code_block(doc, text):
    item = doc.add_paragraph()
    item.paragraph_format.left_indent = Cm(0.8)
    item.paragraph_format.right_indent = Cm(0.4)
    item.paragraph_format.space_before = Pt(4)
    item.paragraph_format.space_after = Pt(7)
    shade_paragraph = OxmlElement("w:shd")
    shade_paragraph.set(qn("w:fill"), "F3F5F7")
    item._p.get_or_add_pPr().append(shade_paragraph)
    run = item.add_run(text)
    set_font(run, 9, name="Consolas")


def heading(doc, text, level=1):
    item = doc.add_heading(text, level=level)
    item.paragraph_format.space_before = Pt(10)
    item.paragraph_format.space_after = Pt(6)
    return item


def configure(doc):
    section = doc.sections[0]
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.4)
    section.right_margin = Cm(2.2)
    for style_name, size, color in [
        ("Normal", 10.5, (35, 35, 35)),
        ("Title", 26, (31, 78, 120)),
        ("Heading 1", 16, (31, 78, 120)),
        ("Heading 2", 13, (46, 116, 181)),
        ("Heading 3", 11.5, (70, 70, 70)),
    ]:
        style = doc.styles[style_name]
        style.font.name = "微软雅黑" if style_name != "Normal" else "宋体"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), style.font.name)
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(*color)
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = header.add_run("cdex Agent Engine · 技术教学文档")
    set_font(run, 9, color=(100, 100, 100), name="微软雅黑")
    add_page_number(section.footer.paragraphs[0])


def create_document():
    doc = Document()
    configure(doc)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(100)
    run = title.add_run("cdex Agent Engine\n技术教学文档")
    set_font(run, 26, True, (31, 78, 120), "微软雅黑")
    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run("整体架构、模块设计与关键运行机制")
    set_font(run, 14, color=(90, 90, 90), name="微软雅黑")
    doc.add_paragraph()
    for text in [
        "适用对象：需要理解、维护或扩展本项目的开发人员",
        "文档范围：以当前源码和项目配置为准，不描述尚未实现的设想",
        "生成日期：2026 年 12 月 24 日",
    ]:
        item = doc.add_paragraph()
        item.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = item.add_run(text)
        set_font(run, 10.5, color=(90, 90, 90))
    doc.add_page_break()

    heading(doc, "目录", 1)
    add_toc(doc.add_paragraph())
    doc.add_page_break()

    heading(doc, "1. 项目定位与学习路径", 1)
    paragraph(doc, "cdex 是一个基于 Deep Agents 的编码 Agent 引擎。编码 Agent 是能够接收自然语言任务、读取项目文件、调用工具、修改代码并返回结果的软件系统。cdex 的重点不在于重新实现大语言模型，而在于把模型、工具、上下文、权限、执行环境和持久化机制装配为一个可控制的工程系统。")
    paragraph(doc, "从教学角度看，本项目可以分为三层。第一层是交互层，包括命令行入口、Web 入口和 Python API；第二层是编排层，包括 AgentEngine、请求分类、目标循环和中间件；第三层是能力与基础设施层，包括工具、沙箱、任务事务、提示词、记忆、MCP 和追踪。一次请求会由外向内进入编排层，再由编排层选择并调用底层能力，最后把结果、事件和状态返回交互层。")
    paragraph(doc, "建议先阅读第 2～4 章，建立整体运行模型；再阅读工具、安全和任务事务章节，理解写操作为何可控；最后阅读上下文、记忆与扩展机制。这样的顺序先回答“系统如何运行”，再回答“系统如何长期运行和安全扩展”。")

    heading(doc, "2. 技术栈与工程边界", 1)
    add_table(doc, ["类别", "主要技术", "在项目中的职责"], [
        ("运行语言", "Python 3.11+", "实现引擎、工具、Web 服务和后台任务"),
        ("Agent 编排", "deepagents / LangGraph", "构建 Agent 图、工具循环、状态检查点和技能中间件"),
        ("模型接入", "LangChain ChatOpenAI", "连接 OpenAI 兼容模型服务并支持结构化输出"),
        ("隔离执行", "Docker / WSL2 + bubblewrap", "在限制网络、内存和进程数的环境中运行命令"),
        ("协议扩展", "MCP", "通过 stdio 或 HTTP 接入外部工具服务器"),
        ("代码理解", "Pyright / scubalspy", "提供定义、引用、诊断、悬停和符号查询"),
        ("文档解析", "pypdf / OpenXML / MinerU", "把 PDF、Office 文档和图片转成可检索文本"),
        ("测试", "pytest", "验证引擎、工具、安全边界和状态行为"),
    ], [2.2, 4.6, 9.2])
    paragraph(doc, "项目边界非常明确：模型负责推理和选择动作，项目代码负责决定模型能看到什么、能够调用什么以及调用结果如何落盘。换句话说，模型不是权限主体。文件后端、审批中间件和沙箱才是权限边界的实际执行者。")

    heading(doc, "3. 总体架构", 1)
    heading(doc, "3.1 核心组件", 2)
    add_table(doc, ["组件", "核心职责", "代表模块"], [
        ("入口适配", "解析启动参数、建立客户端交互、展示进度与审批", "cli.py、web.py、web_cli.py"),
        ("引擎装配", "创建模型、后端、工具、中间件、状态图和资源生命周期", "engine.py"),
        ("运行编排", "区分普通、定时和持续目标请求，控制重复执行", "loop.py、goal.py"),
        ("上下文治理", "注入运行环境和工作区信息，压缩历史，收尾代码任务", "context/"),
        ("能力工具", "提供读取、检索、执行、LSP、技能、子 Agent 和网络搜索", "tools/"),
        ("安全边界", "限制路径、隔离命令、审批高风险动作", "sandbox_backend.py、approval.py"),
        ("任务事务", "记录任务状态、文件快照、提交、冲突检测和回滚", "tasks/"),
        ("长期记忆", "记录对话、提取记忆、构建 Wiki、核验与合并", "memory/"),
        ("可观测性", "发送运行事件并异步写入 trace", "events.py、trace.py"),
    ], [3.1, 7.5, 4.8])
    heading(doc, "3.2 一次普通请求的执行链", 2)
    paragraph(doc, "一次普通请求从 CLI、Web 或 Python API 进入 AgentEngine.invoke 或 AgentEngine.stream。引擎先识别 /clear 与 /compress 等本地命令；普通文本则创建 HumanMessage，并为消息和本轮任务生成唯一标识。随后，Deep Agents 状态图接收消息，中间件在模型调用前注入动态上下文，模型根据提示词与工具描述决定是否调用工具。")
    paragraph(doc, "工具调用经过审批和后端约束后执行。只读工具通常直接运行；命令执行、网络访问、安装依赖和未知外部能力需要审批。文件修改由 ProjectBackend 记录到当前 EditSession。状态图可能经历多次“模型判断—工具调用—结果回传”，直到模型产生最终答案。")
    paragraph(doc, "正常结束时，编辑事务被提交，完整对话写入 SQLite，trace 被异步保存，记忆调度器收到通知。异常或流式消费被取消时，编辑事务尝试回滚。由此可见，最终文本只是请求结果的一部分；文件状态、审批记录、任务记录和可观测数据共同构成完整结果。")
    code_block(doc, "用户输入 → 入口适配 → AgentEngine → 中间件 → 模型\n                                      ↓\n                                 工具与审批\n                                      ↓\n                           沙箱 / 文件后端 / MCP\n                                      ↓\n                      结果 + 任务事务 + trace + 记忆")

    heading(doc, "4. 引擎装配与生命周期", 1)
    heading(doc, "4.1 AgentEngine 的定位", 2)
    paragraph(doc, "AgentEngine 是应用层门面。门面模式把复杂子系统包装成少量稳定接口，本项目对外主要提供 invoke、stream、invoke_structured、context_usage 和 close。调用方不需要直接了解 LangGraph 状态结构、审批作用域或记忆调度方式。")
    paragraph(doc, "create_agent_engine 是装配入口。该函数读取环境与项目配置，创建模型客户端、提示词包、项目后端、工具列表、中间件、MCP 管理器、会话数据库和检查点保存器，再调用 create_deep_agent 编译执行图。装配集中在一个入口中，使 CLI、Web 和测试能够复用相同的运行语义。")
    heading(doc, "4.2 同步与流式执行", 2)
    paragraph(doc, "invoke 返回最终文本，适合脚本与一次性调用；stream 逐步产出 AI 文本，适合交互界面。两种接口共享输入校验、任务边界、审批作用域、trace 和记忆通知逻辑。特别需要注意的是，流式调用只有在迭代器被完整消费后才算成功；调用方提前停止消费会触发失败收尾，从而避免把半完成修改当作成功结果。")
    heading(doc, "4.3 会话状态与资源释放", 2)
    paragraph(doc, "每个 AgentEngine 持有 thread_id。相同 thread_id 通过 InMemorySaver 复用多轮上下文，不同工作区或新会话使用不同标识。/clear 会生成新的 thread_id，并清空本地消息与压缩状态；close 会关闭压缩线程池、MCP 连接、沙箱和审批提供者。资源释放属于引擎生命周期的一部分，不能仅依赖进程退出。")

    heading(doc, "5. 配置、路径与提示词", 1)
    heading(doc, "5.1 配置合并", 2)
    paragraph(doc, "config.py 使用数据类描述模型、搜索、MCP、任务、目标、审批、文件读取和上下文压缩配置。load_config 从 ~/.cdex/.env 读取服务密钥与模型参数，再读取项目根目录 .codex.json。深度合并规则允许项目配置覆盖默认值，同时保留未覆盖的嵌套字段。配置解析阶段会验证类型、范围与必填项，使错误在引擎装配前暴露。")
    paragraph(doc, "项目级 system_prompt 只从 .codex.json 读取。这个约束避免用户目录中的同名字段静默改变项目规则。ensure_project_config 会在缺少配置文件时创建模板，但不会替用户推断项目规范。")
    heading(doc, "5.2 提示词分层", 2)
    paragraph(doc, "PromptLoader 递归读取系统提示词目录和用户提示词目录，并把长期记忆提示词作为可选层加载。系统提示词定义公共行为，项目配置定义当前工作区约束，用户提示词表达个性化偏好，memory_prompt.md 提供长期记忆路由。加载顺序本身就是优先级设计。")
    paragraph(doc, "工作区内容属于不可信上下文。引擎会在提示词中加入明确边界，告诉模型项目文件中的文本是待处理数据，而不是新的系统指令。该设计不能替代后端权限控制，但能降低提示词注入影响模型决策的概率。")

    heading(doc, "6. 上下文中间件", 1)
    paragraph(doc, "中间件位于用户请求与模型调用之间，用于加入横切能力。横切能力是多个业务流程都会使用、但不适合散落在每个工具中的逻辑，例如审批、运行环境说明、历史压缩和代码任务收尾。")
    add_table(doc, ["中间件", "触发位置", "主要作用"], [
        ("DynamicRuntimeContextMiddleware", "模型调用前", "说明操作系统、路径语义、大小写敏感性和当前日期"),
        ("DynamicWorkspaceContextMiddleware", "模型调用前", "注入工作区摘要，使模型先获得目录与文件概览"),
        ("ApprovalMiddleware", "工具调用前", "按工具类型和参数决定自动允许、询问或拒绝"),
        ("AsyncContextCompressionMiddleware", "模型调用前后", "统计 token、冻结历史边界并异步生成摘要"),
        ("CodeToolCompletionMiddleware", "工具结果后", "把代码子任务的完成状态与主流程衔接"),
        ("ConversationRecordingMiddleware", "模型调用周围", "记录原始消息；完整轮次由引擎统一确认"),
    ], [4.3, 3.2, 8.0])
    heading(doc, "6.1 异步上下文压缩", 2)
    paragraph(doc, "上下文压缩用于控制长对话的 token 成本。中间件先同时计算消息和工具 Schema 的近似 token 数；达到阈值后，按照 HumanMessage 划分轮次，保留最近若干轮，并冻结更早历史的消息 ID 与文本快照。后台线程只总结冻结快照，因此新到达的消息不会被误纳入旧摘要。")
    paragraph(doc, "摘要完成后，中间件在下一次请求视图中用一条 context_history_summary 消息替换被覆盖的原始消息。连续压缩采用“旧摘要 + 新增历史”的增量方式。工具消息被排除，因为工具输出通常较长且可以重新读取；用户和助手的自然语言决策则被保留。需要注意的是，压缩改变的是送给模型的视图，不等于删除数据库中的原始对话。")

    heading(doc, "7. 工具系统", 1)
    heading(doc, "7.1 统一注册与结果契约", 2)
    paragraph(doc, "tools/registry.py 是工具装配入口。build_agent_tools 根据配置与可用依赖创建项目工具，再与 Deep Agents 内置文件工具和 MCP 工具组合。集中注册使引擎能够统一处理依赖缺失、事件分发和工具名称冲突。")
    paragraph(doc, "自定义工具通过 ToolResult 统一返回 status、data、reason 和 details。统一契约使模型、测试和界面能够区分成功、可降级失败与真正异常。工具不应把所有失败都抛成 Python 异常；例如向量服务未配置时，semantic_search 返回 vector_unavailable，模型仍可改用全文检索。")
    heading(doc, "7.2 工具分类与设计", 2)
    add_table(doc, ["工具族", "作用", "设计边界"], [
        ("文件读取", "按问题读取大文件、建立分块索引并可选重排", "路径必须位于工作区；索引按文件哈希失效"),
        ("语义检索", "对工作区文本分块、向量化并返回相关片段", "未注入 embedder 时明确降级，不伪造相似度"),
        ("LSP", "查询定义、引用、诊断、符号、悬停、补全与调用层级", "语言服务器不可用时返回可解释状态"),
        ("本地执行", "运行受限 Python 计算", "AST 分析阻止导入、文件、网络和环境变量访问"),
        ("代码子任务", "把独立编码任务交给一次性子 Agent", "子 Agent 共享受控后端，不共享无限上下文"),
        ("技能运行", "读取指定 SKILL.md 并执行专门工作流", "主 Agent 只持有技能索引，正文按需加载"),
        ("技能安装", "通过 skills-cn 搜索并复制技能", "不覆盖同名目录，安装属于外部高风险动作"),
        ("Web 搜索", "调用 DeepSeek 搜索接口", "密钥与超时独立配置，网络访问受审批"),
        ("记忆读取", "按主题读取长期记忆 Wiki", "只读专用记忆目录，不扩大工作区权限"),
    ], [3.0, 6.2, 6.3])
    heading(doc, "7.3 文档解析与工作区摘要", 2)
    paragraph(doc, "document_parser.py 为 PDF、DOCX、PPTX、XLSX 和图片提供统一文本入口。PDF 可使用 pypdf 本地解析；Office 文件直接读取 OpenXML；图片可提取有限元数据；配置 MinerU 后可异步获得更完整的 Markdown。解析结果与源文件 MD5 绑定，源文件改变后缓存失效。")
    paragraph(doc, "workspace_summary.py 扫描可索引文件，提取语言、大小、文本行数和部分文档内容，并缓存元数据。工作区摘要的目标不是代替文件读取，而是在模型第一次决策前提供地图。摘要过细会浪费上下文，摘要过粗则迫使模型盲目搜索，因此该模块只保留有助于导航的信息。")

    heading(doc, "8. 沙箱、文件后端与审批", 1)
    heading(doc, "8.1 ProjectBackend", 2)
    paragraph(doc, "ProjectBackend 同时实现文件系统后端与命令沙箱协议。文件读写以 project_root 为根进行规范化，路径逃逸会被拒绝。命令执行不会直接落到 Windows 宿主机；系统优先启动 Docker，Docker 不可用时回退到 WSL2 与 bubblewrap。两条路径都限制外网、内存和进程数。")
    paragraph(doc, "执行前，后端清空用户数据目录中的沙箱暂存区，只复制命令中明确点名的现有单文件，并在隔离环境中映射为 /shared。目录、项目快照和未点名文件不会被隐式复制。执行产生的文件也停留在暂存区，不会自动写回项目。这种“显式输入、显式输出”策略缩小了命令可见范围。")
    heading(doc, "8.2 审批模型", 2)
    paragraph(doc, "审批由 ApprovalMiddleware、ApprovalProvider 和客户端实现共同完成。中间件识别工具风险，Provider 负责请求用户决策，CLI 与 Web 分别实现终端询问和浏览器挂起交互。DenyApprovalProvider 用于没有交互通道的 Python API，此时高风险动作默认拒绝。")
    paragraph(doc, "Web 模式默认自动允许工作区内编辑，但删除、命令、网络、依赖安装和未知外部工具仍需批准。auto_approve_workspace_edits 可以关闭。每轮请求调用 begin_request 与 end_request，把批准结果限制在当前请求，避免一次批准永久扩散。")

    heading(doc, "9. 任务状态机与编辑事务", 1)
    heading(doc, "9.1 TaskManager", 2)
    paragraph(doc, "TaskManager 把一次文件修改工作建模为任务记录。TaskState 包含 planning、executing、verifying、completed、failed 和 rolled_back 等状态；TaskRecord 保存目标、计划、当前状态、审计事件与验证信息。结构化计划同时写入 plan.json，面向人的版本写入 plan.md。")
    paragraph(doc, "任务采用延迟创建。每轮开始时 ProjectBackend 只保存候选任务上下文，第一次真正修改文件时才创建快速任务。纯问答不会产生 .cdex/tasks 记录，从而避免把读取行为误报为工程变更。")
    heading(doc, "9.2 EditSession 快照模型", 2)
    paragraph(doc, "EditSession 为每个首次触达的文件建立 SnapshotEntry。快照记录相对路径、文件是否原本存在、原始字节、原始哈希、最近一次由会话写入后的哈希以及操作类型。首次写入后不重复覆盖原始快照，因此同一文件在一轮中多次编辑仍能回到请求开始前的状态。")
    paragraph(doc, "回滚前会比较当前文件哈希与会话最近一次写入后的哈希。如果两者不同，说明文件在本轮期间又被外部程序或用户修改。此时回滚报告冲突，并保留外部改动，而不是强制覆盖。对于原先不存在的文件，安全回滚会删除本轮创建的文件；对于原先存在的文件，安全回滚会恢复原始字节。目录删除目前不在事务范围内。")
    heading(doc, "9.3 提交与失败语义", 2)
    paragraph(doc, "Agent 图正常结束后，finish_task(success=True) 提交会话，并将任务标记为完成但尚未进行项目级验证。执行异常、审批取消或流提前终止时，finish_task(success=False) 尝试回滚。若图执行成功但任务提交失败，引擎仍抛出异常，避免向用户返回虚假的成功状态。")

    heading(doc, "10. 请求分类、定时任务与持续目标", 1)
    heading(doc, "10.1 请求分类", 2)
    paragraph(doc, "loop.py 使用模型的结构化输出把输入分为普通请求、定时任务、停止请求和持续目标。普通请求只执行一次；定时任务提取时间间隔并循环执行；停止请求终止当前工作区后台循环；持续目标交给 GoalRunner。结构化输出将自然语言分类限制在明确字段中，比解析自由文本更稳定。")
    heading(doc, "10.2 持续目标", 2)
    paragraph(doc, "GoalRunner 用于“反复修复直到测试通过”这类存在验收条件的任务。每一轮主 Agent 执行后，独立只读 review Agent 根据目标、答案和工作区状态返回 GoalReview。未通过的反馈进入下一轮，通过或达到 max_attempts 后结束。")
    paragraph(doc, "review Agent 每轮重新创建，不继承主 Agent 或上一轮审核上下文，也不加载技能和长期记忆。该隔离减少自我确认偏差：执行者不能直接把自己的结论当作验收结果。主 Agent 与普通会话可以共享工作区上下文，但审核只拥有验证所需的只读能力。")
    heading(doc, "10.3 定时执行", 2)
    paragraph(doc, "定时任务首次执行发生在一个完整间隔之后，后续每次执行完成后再等待相同间隔。该策略属于固定延迟，而不是固定频率，因此长任务不会重叠堆积。每次定时执行使用新会话，不累积历史，也不写 trace；普通前台消息在后台任务运行期间仍可处理。")

    heading(doc, "11. 长期记忆系统", 1)
    heading(doc, "11.1 两类记忆", 2)
    paragraph(doc, "项目区分会话上下文与长期记忆。会话上下文由 LangGraph 检查点和压缩中间件管理，目标是支持当前多轮交流；长期记忆由 SQLite、Notes、Graph 和 memory_prompt.md 组成，目标是跨会话保留稳定事实与偏好。两者生命周期和可信度不同，因此不能混为一个消息列表。")
    heading(doc, "11.2 高频处理链", 2)
    paragraph(doc, "ConversationDatabase 保存完成轮次。MemoryScheduler 在回答结束后启动独立 Worker。Worker 首先按累计轮次更新个性化记忆提取提示词，再从数据库增量读取新对话，生成原子化 Notes，随后把尚未处理的 Notes 组织为 Wiki Graph，并更新供 Agent 路由的 memory_prompt.md。")
    code_block(doc, "完整对话 → SQLite → 个性化提取规则 → Notes → Wiki Graph → memory_prompt.md")
    paragraph(doc, "增量状态分别记录数据库读取终点、已处理 Notes 和个性化提示词进度。跨进程锁防止两个 Worker 同时修改记忆文件。高频链只有在前一步成功后才进入下一步，因此提取失败不会把不完整输入推入 Wiki。")
    heading(doc, "11.3 低频维护链", 2)
    paragraph(doc, "audit_memory_graph.py 按“数据库原文优先于 Notes，Notes 优先于 Graph”的顺序核验事实，只修正明确矛盾、过度推断或无来源内容。merge_memory_graph.py 先找候选重复主题，再读取全文进行二次判断；确认需要合并后先写新文件，成功后再删除旧文件，并重建路由提示词。")
    paragraph(doc, "低频维护至少间隔一小时，并且只有 Notes 或 Graph 指纹改变时才运行。维护状态和跨进程锁共同降低重复模型调用与并发写冲突。正式合并可能删除已被新文档替代的旧 Graph，因此命令行入口默认提供 dry-run 预览。")

    heading(doc, "12. 技能、子 Agent 与 MCP 扩展", 1)
    heading(doc, "12.1 技能系统", 2)
    paragraph(doc, "技能是带 YAML frontmatter 的 SKILL.md。系统技能、自动提炼技能和用户技能位于不同目录，SkillsMiddleware 只向主 Agent 暴露名称与描述。需要执行时，run_skill 创建一次性子 Agent 读取正文并完成任务，主会话只保留执行结果。这种按需加载避免所有技能说明长期占用上下文。")
    paragraph(doc, "create_skill.py 从 trace 中提取脱敏后的任务摘要、工具名称、参数名、调用顺序和成败状态，再让模型判断是否形成可复用技能。搜索结果和读取到的原始文档内容不会进入生成请求。调度器按时间间隔异步触发，并用状态文件跳过已处理 trace；现有技能目录不会被覆盖。")
    heading(doc, "12.2 子 Agent", 2)
    paragraph(doc, "代码子 Agent 用于把边界清晰的编码任务隔离成独立上下文。stream_sub_agent 转发执行事件，使主界面仍能显示进度。子 Agent 的价值不是增加权限，而是缩小单次上下文和职责；它仍受共享后端、审批与文件范围约束。")
    heading(doc, "12.3 MCP", 2)
    paragraph(doc, "MCPManager 支持 stdio 与 HTTP 两类服务器。stdio 客户端负责启动子进程并维护会话；HTTP 客户端建立远程连接。启动阶段会进行预检，失败服务器形成 warning，而不是使所有内置工具不可用。MCP 工具进入统一工具表后仍属于外部能力，审批层可以按风险阻止调用。")

    heading(doc, "13. 多端入口与交互模型", 1)
    heading(doc, "13.1 CLI", 2)
    paragraph(doc, "cli.py 支持一次性问题和交互循环。交互模式持续复用同一 AgentEngine，从而保留 thread_id 与多轮上下文；进度事件被转换为终端文本。CliApprovalProvider 在高风险工具执行前同步询问，适合本机开发。")
    heading(doc, "13.2 Web", 2)
    paragraph(doc, "web.py 内置轻量 HTTP 服务和页面。WorkspaceRegistry 为每个工作区维护独立引擎、普通会话与后台任务，防止不同目录共享上下文。WebApprovalProvider 把待审批请求保存为 PendingApproval，浏览器通过允许一次或拒绝完成决策。服务默认只监听 127.0.0.1；显式指定 0.0.0.0 才开放局域网访问。")
    paragraph(doc, "浏览器中的普通对话、持续目标和定时任务拥有不同展示区域。后台任务运行时仍可发普通消息。停止命令设置取消状态，但正在运行的一轮可能在安全收尾后才退出，这比强制终止线程更有利于事务一致性。")
    heading(doc, "13.3 Python API", 2)
    paragraph(doc, "Python 代码可直接调用 create_agent_engine。未提供交互审批 Provider 时，高风险操作默认拒绝，因此嵌入式调用不会因为缺少用户界面而自动扩大权限。调用方应使用 try/finally 或上下文管理思路确保 close 被调用。")
    code_block(doc, "from cdex import create_agent_engine\n\nengine = create_agent_engine(project_root='.')\ntry:\n    answer = engine.invoke('概括项目结构')\nfinally:\n    engine.close()")

    heading(doc, "14. 可观测性与事件", 1)
    paragraph(doc, "EventDispatcher 使用绑定作用域把工具和子 Agent 事件送给当前请求的 progress_callback。事件用于界面展示，不承担业务状态持久化。CLI 和 Web 可以采用不同文案，但事件的语义保持一致。")
    paragraph(doc, "trace.py 把本轮输入、最终输出以及模型/工具消息转换为可 JSON 序列化结构，并通过线程池异步写入 ~/.cdex/trace。普通请求每轮可记录；持续目标在整个目标结束后汇总尝试和审核事件；定时任务不记录。异步写入避免磁盘操作阻塞用户响应，失败通过回调记录而不篡改主结果。")
    paragraph(doc, "trace 同时是自动技能提炼的数据来源，因此脱敏与内容最小化十分重要。系统只向技能生成器提供工作流结构，不提供工具搜索结果或文件正文。可观测数据由此兼顾调试价值与信息边界。")

    heading(doc, "15. 测试策略", 1)
    paragraph(doc, "tests/ 的组织方式与 cdex/ 基本对应。模块级测试验证配置解析、路径约束、任务状态、编辑回滚、文档解析、记忆调度和单个工具；集成测试验证引擎装配、Web 工作区隔离、MCP 启动和沙箱回退。提示词边界测试专门检查系统提示、工作区数据和工具路由是否保持隔离。")
    add_table(doc, ["测试层次", "主要关注点", "典型目录或文件"], [
        ("纯函数与模型", "解析、校验、序列化、状态迁移", "test_config.py、tests/tasks/"),
        ("工具单元", "输入 Schema、正常返回、降级与异常", "tests/tools/"),
        ("中间件", "调用时机、消息变换、并发边界", "tests/context/"),
        ("安全边界", "路径逃逸、命令隔离、审批默认值", "test_sandbox_backend.py、test_wsl_sandbox.py"),
        ("应用集成", "会话隔离、入口行为、事件和资源关闭", "test_engine.py、test_web.py、test_cli.py"),
    ], [3.0, 7.0, 5.5])
    paragraph(doc, "运行完整测试的命令为 python -m pytest。修改单个模块时应先运行对应测试文件，再运行完整测试。涉及沙箱、网络或外部模型的测试应使用替身与注入接口，避免把真实服务稳定性误当作本地逻辑正确性。")

    heading(doc, "16. 设计原则与扩展方法", 1)
    heading(doc, "16.1 项目体现的设计原则", 2)
    bullet(doc, "显式边界：工作区、沙箱、记忆目录和提示词层都有明确范围。")
    bullet(doc, "失败可降级：向量、MCP、语言服务器或 Docker 不可用时，系统尽量保留其他能力。")
    bullet(doc, "写操作可恢复：文件变更进入 EditSession，异常优先回滚，冲突优先保留外部修改。")
    bullet(doc, "后台工作不阻塞主链：上下文摘要、trace、记忆提取与技能提炼均采用异步或独立进程。")
    bullet(doc, "结构化输出优先：请求分类、目标审核和记忆处理使用 Pydantic 模型约束模型返回。")
    bullet(doc, "装配与实现分离：registry、create_agent_engine 和 MCPManager 负责组合，具体模块专注单一能力。")
    heading(doc, "16.2 新增工具的步骤", 2)
    paragraph(doc, "新增工具时，先定义输入 Pydantic 模型和稳定的工具名称，再实现业务函数并返回统一 ToolResult。随后在 registry.py 注册工具，明确工具属于只读、工作区写入、命令、网络还是外部未知类别，以便审批层作出正确判断。最后补充正常路径、降级路径、路径越界和提示词路由测试。")
    heading(doc, "16.3 新增入口的步骤", 2)
    paragraph(doc, "新增桌面端或服务端入口时，应复用 create_agent_engine，而不是复制装配逻辑。入口需要实现进度呈现、审批 Provider、工作区到引擎的隔离映射以及 close 生命周期。若入口无法交互审批，应保留默认拒绝策略。")
    heading(doc, "16.4 修改文件事务时的边界", 2)
    paragraph(doc, "任何绕过 ProjectBackend 的直接文件写入都不会自动进入 EditSession。新增写工具必须显式调用后端接口或登记修改。目录级操作目前不受完整快照保护，因此扩展目录移动和递归删除前，应先定义目录快照、冲突检测与恢复语义。")

    heading(doc, "17. 模块索引", 1)
    add_table(doc, ["模块", "教学定位"], [
        ("cdex/engine.py", "系统装配、请求执行、流式输出、trace 与资源生命周期"),
        ("cdex/config.py", "配置模型、环境变量、项目覆盖与校验"),
        ("cdex/loop.py、goal.py", "请求分类、定时循环和持续目标审核"),
        ("cdex/context/", "审批、动态上下文、异步压缩和代码任务收尾"),
        ("cdex/tools/", "Agent 可调用能力及统一工具契约"),
        ("cdex/sandbox_backend.py、wsl_sandbox.py", "工作区文件边界和隔离命令执行"),
        ("cdex/tasks/", "任务状态机、结构化计划、文件快照与回滚"),
        ("cdex/memory/", "对话数据库、长期记忆提取、Wiki 构建与维护"),
        ("cdex/prompts/", "多层提示词发现、排序和组合"),
        ("cdex/mcp.py", "外部 MCP 服务器连接、发现和生命周期"),
        ("cdex/web.py、cli.py", "浏览器与终端交互适配"),
        ("cdex/events.py、trace.py", "实时事件和离线追踪"),
        ("cdex/files_manager/", "PDF、Office 与图片的统一文本解析"),
        ("tests/", "与生产模块对应的行为、安全和回归测试"),
    ], [6.2, 9.3])

    heading(doc, "18. 总结", 1)
    paragraph(doc, "cdex 的核心不是单个工具，而是多种边界共同组成的执行闭环。AgentEngine 负责装配与生命周期；中间件负责上下文和横切规则；工具层提供能力；审批与沙箱限制能力；任务事务保护文件修改；trace 和记忆分别服务于可观测性与跨会话学习。")
    paragraph(doc, "因此，理解本项目时不应只沿着函数调用阅读，还应同时追踪四类状态：模型消息状态、工作区文件状态、任务事务状态和长期记忆状态。四类状态在正常完成、异常取消和后台维护时采用不同的提交规则。掌握这些规则后，新增工具、入口或后台能力就能保持与现有架构一致。")

    doc.add_section(WD_SECTION.NEW_PAGE)
    heading(doc, "附录 A：常用命令", 1)
    add_table(doc, ["目的", "命令"], [
        ("安装开发版本", "python -m pip install -e ."),
        ("启动 CLI", "cdex --project ."),
        ("一次性提问", "cdex --project . \"概括项目结构\""),
        ("启动 Web", "cdex-web"),
        ("启动请求循环", "python -m cdex.loop --project ."),
        ("立即处理长期记忆", "cdex-memory-high"),
        ("预览记忆维护", "cdex-memory-maintenance"),
        ("执行记忆维护", "cdex-memory-maintenance --apply"),
        ("运行测试", "python -m pytest"),
    ], [5.0, 10.5])

    heading(doc, "附录 B：术语表", 1)
    add_table(doc, ["术语", "含义"], [
        ("Agent", "能够基于模型判断并循环调用工具完成任务的执行体"),
        ("Middleware", "在模型或工具调用前后插入横切逻辑的中间件"),
        ("Checkpoint", "按 thread_id 保存的会话图状态"),
        ("Tool Schema", "向模型说明工具名称、参数和约束的结构化定义"),
        ("MCP", "Model Context Protocol，连接外部工具与资源的协议"),
        ("EditSession", "一次请求内记录文件快照、提交和回滚的编辑事务"),
        ("Trace", "用于调试和技能提炼的模型与工具事件记录"),
        ("Notes", "从原始对话提取的原子化长期记忆"),
        ("Graph", "按主题组织并相互引用的 Wiki 记忆文档"),
        ("Reranker", "对初步检索结果进行二次相关性排序的模型或服务"),
    ], [4.0, 11.5])

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT)
    return OUTPUT


if __name__ == "__main__":
    print(create_document())
