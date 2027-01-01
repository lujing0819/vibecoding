from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "documents" / "cdex项目技术教学课件.pptx"

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

FONT_UI = "Microsoft YaHei"
FONT_CODE = "Cascadia Mono"

BG = RGBColor(11, 16, 32)
PANEL = RGBColor(20, 29, 51)
PANEL_2 = RGBColor(25, 38, 64)
TEXT = RGBColor(239, 244, 255)
MUTED = RGBColor(161, 177, 205)
CYAN = RGBColor(64, 214, 220)
BLUE = RGBColor(82, 140, 255)
ORANGE = RGBColor(255, 167, 74)
GREEN = RGBColor(91, 214, 143)
RED = RGBColor(255, 111, 120)
PURPLE = RGBColor(177, 126, 255)
LINE = RGBColor(52, 70, 102)
CODE_BG = RGBColor(8, 13, 26)

prs = Presentation()
prs.slide_width = SLIDE_W
prs.slide_height = SLIDE_H


def add_rect(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: RGBColor,
    line: RGBColor | None = None,
    radius: bool = True,
):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shape = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    return shape


def add_text(
    slide,
    text: str,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    size: float = 16,
    color: RGBColor = TEXT,
    bold: bool = False,
    font: str = FONT_UI,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
    margin: float = 0.0,
):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = Inches(margin)
    frame.margin_right = Inches(margin)
    frame.margin_top = Inches(margin)
    frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = valign
    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    paragraph.line_spacing = 1.08
    run = paragraph.add_run()
    run.text = text
    run.font.name = font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    return box


def add_footer(slide, source: str | None = None) -> None:
    slide_no = len(prs.slides)
    add_rect(slide, 0.45, 7.12, 12.43, 0.012, fill=LINE, radius=False)
    if source:
        add_text(slide, source, 0.55, 7.17, 10.7, 0.18, size=8.5, color=MUTED)
    add_text(slide, f"{slide_no:02d}", 12.0, 7.15, 0.65, 0.2, size=9, color=MUTED, align=PP_ALIGN.RIGHT)


def add_base(
    module: str,
    title: str,
    takeaway: str,
    *,
    source: str | None = None,
    accent: RGBColor = CYAN,
):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    background = slide.background
    background.fill.solid()
    background.fill.fore_color.rgb = BG
    add_rect(slide, 0.52, 0.38, 1.7, 0.34, fill=accent)
    add_text(slide, module, 0.64, 0.43, 1.45, 0.18, size=9.5, color=BG, bold=True)
    add_text(slide, title, 0.55, 0.78, 12.15, 0.52, size=27, color=TEXT, bold=True)
    add_rect(slide, 0.55, 1.39, 0.07, 0.34, fill=accent, radius=False)
    add_text(slide, takeaway, 0.76, 1.38, 11.85, 0.42, size=13.3, color=MUTED)
    add_footer(slide, source)
    return slide


def add_card(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    body: str,
    *,
    accent: RGBColor = CYAN,
    number: str | None = None,
):
    add_rect(slide, x, y, w, h, fill=PANEL, line=LINE)
    add_rect(slide, x, y, 0.08, h, fill=accent, radius=False)
    title_x = x + 0.23
    if number:
        add_rect(slide, x + 0.22, y + 0.22, 0.46, 0.46, fill=accent)
        add_text(slide, number, x + 0.22, y + 0.26, 0.46, 0.18, size=10.5, color=BG, bold=True, align=PP_ALIGN.CENTER)
        title_x = x + 0.82
    add_text(slide, title, title_x, y + 0.2, w - (title_x - x) - 0.2, 0.4, size=16, bold=True)
    add_text(slide, body, x + 0.23, y + 0.76, w - 0.46, h - 0.94, size=11.6, color=MUTED)


def add_cards_slide(
    module: str,
    title: str,
    takeaway: str,
    cards: Sequence[tuple[str, str]],
    *,
    source: str | None = None,
    accent: RGBColor = CYAN,
):
    slide = add_base(module, title, takeaway, source=source, accent=accent)
    count = len(cards)
    if count == 2:
        positions = [(0.6, 2.02, 5.95, 4.72), (6.78, 2.02, 5.95, 4.72)]
    elif count == 3:
        positions = [(0.58 + index * 4.22, 2.03, 4.0, 4.7) for index in range(3)]
    elif count == 4:
        positions = [
            (0.6, 2.0, 5.95, 2.18),
            (6.78, 2.0, 5.95, 2.18),
            (0.6, 4.48, 5.95, 2.18),
            (6.78, 4.48, 5.95, 2.18),
        ]
    else:
        raise ValueError("cards 只支持 2、3 或 4 项")
    palette = (accent, BLUE, ORANGE, GREEN)
    for index, ((card_title, body), position) in enumerate(zip(cards, positions), 1):
        add_card(slide, *position, card_title, body, accent=palette[(index - 1) % len(palette)], number=f"{index:02d}")
    return slide


def add_flow_slide(
    module: str,
    title: str,
    takeaway: str,
    nodes: Sequence[tuple[str, str]],
    *,
    details: Sequence[tuple[str, str]] = (),
    source: str | None = None,
    accent: RGBColor = CYAN,
):
    slide = add_base(module, title, takeaway, source=source, accent=accent)
    count = len(nodes)
    gap = 0.28
    total_w = 12.1
    node_w = (total_w - gap * (count - 1)) / count
    start_x = 0.62
    y = 2.18
    palette = (accent, BLUE, PURPLE, ORANGE, GREEN, CYAN, RED)
    for index, (node_title, body) in enumerate(nodes):
        x = start_x + index * (node_w + gap)
        color = palette[index % len(palette)]
        add_rect(slide, x, y, node_w, 1.55, fill=PANEL, line=color)
        add_text(slide, node_title, x + 0.15, y + 0.22, node_w - 0.3, 0.32, size=13.3, bold=True, align=PP_ALIGN.CENTER)
        add_text(slide, body, x + 0.14, y + 0.7, node_w - 0.28, 0.62, size=9.9, color=MUTED, align=PP_ALIGN.CENTER)
        if index < count - 1:
            add_rect(slide, x + node_w + 0.06, y + 0.66, 0.16, 0.22, fill=color, radius=False)
    if details:
        detail_count = len(details)
        detail_gap = 0.26
        detail_w = (12.1 - detail_gap * (detail_count - 1)) / detail_count
        for index, (detail_title, detail_body) in enumerate(details):
            x = 0.62 + index * (detail_w + detail_gap)
            add_card(slide, x, 4.35, detail_w, 2.15, detail_title, detail_body, accent=palette[(index + 1) % len(palette)])
    return slide


def add_compare_slide(
    module: str,
    title: str,
    takeaway: str,
    left: tuple[str, Sequence[str]],
    right: tuple[str, Sequence[str]],
    *,
    source: str | None = None,
    accent: RGBColor = CYAN,
):
    slide = add_base(module, title, takeaway, source=source, accent=accent)
    for index, (panel, x, color) in enumerate(((left, 0.62, BLUE), (right, 6.8, accent))):
        heading, items = panel
        add_rect(slide, x, 2.05, 5.92, 4.7, fill=PANEL, line=color)
        add_text(slide, heading, x + 0.28, 2.3, 5.35, 0.4, size=19, bold=True, color=color)
        for item_index, item in enumerate(items, 1):
            y = 3.02 + (item_index - 1) * 0.91
            add_rect(slide, x + 0.3, y, 0.34, 0.34, fill=color)
            add_text(slide, str(item_index), x + 0.3, y + 0.045, 0.34, 0.16, size=8.8, color=BG, bold=True, align=PP_ALIGN.CENTER)
            add_text(slide, item, x + 0.8, y - 0.02, 4.72, 0.62, size=12.3, color=MUTED)
    return slide


def add_table_slide(
    module: str,
    title: str,
    takeaway: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    widths: Sequence[float] | None = None,
    source: str | None = None,
    accent: RGBColor = CYAN,
):
    slide = add_base(module, title, takeaway, source=source, accent=accent)
    x = 0.62
    y = 2.0
    total_w = 12.1
    if widths is None:
        widths = [total_w / len(headers)] * len(headers)
    scale = total_w / sum(widths)
    widths = [value * scale for value in widths]
    row_h = min(0.78, 4.8 / (len(rows) + 1))
    cursor = x
    for header, width in zip(headers, widths):
        add_rect(slide, cursor, y, width - 0.02, row_h, fill=accent, radius=False)
        add_text(slide, header, cursor + 0.1, y + 0.14, width - 0.22, row_h - 0.18, size=11, color=BG, bold=True, align=PP_ALIGN.CENTER)
        cursor += width
    palette = (PANEL, PANEL_2)
    for row_index, row in enumerate(rows):
        cursor = x
        row_y = y + row_h * (row_index + 1)
        for value, width in zip(row, widths):
            add_rect(slide, cursor, row_y, width - 0.02, row_h - 0.02, fill=palette[row_index % 2], line=LINE, radius=False)
            add_text(slide, value, cursor + 0.12, row_y + 0.1, width - 0.25, row_h - 0.16, size=10.1, color=TEXT if row_index % 2 == 0 else MUTED, valign=MSO_ANCHOR.MIDDLE)
            cursor += width
    return slide


def _code_lines(path: str, segments: Sequence[tuple[int, int]], *, drop_comments: bool = True) -> tuple[str, str]:
    target = ROOT / path
    lines = target.read_text(encoding="utf-8").splitlines()
    rendered: list[str] = []
    source_parts: list[str] = []
    for segment_index, (start, end) in enumerate(segments):
        if start < 1 or end > len(lines) or start > end:
            raise ValueError(f"无效代码范围: {path}:{start}-{end}")
        if segment_index:
            rendered.append("   · │ …")
        source_parts.append(f"L{start}-L{end}")
        for line_no in range(start, end + 1):
            line = lines[line_no - 1].rstrip().expandtabs(4)
            stripped = line.strip()
            if not stripped:
                continue
            if drop_comments and stripped.startswith("#"):
                continue
            if drop_comments and stripped.startswith(('"""', "'''")):
                continue
            rendered.append(f"{line_no:>4} │ {line}")
    if len(rendered) > 34:
        raise ValueError(f"代码片段过长: {path} 共 {len(rendered)} 行")
    return "\n".join(rendered), f"源码：{path}:{', '.join(source_parts)}"


def add_code_slide(
    module: str,
    title: str,
    takeaway: str,
    path: str,
    segments: Sequence[tuple[int, int]],
    insights: Sequence[tuple[str, str]],
    *,
    accent: RGBColor = CYAN,
    drop_comments: bool = True,
):
    code, source = _code_lines(path, segments, drop_comments=drop_comments)
    slide = add_base(module, title, takeaway, source=source, accent=accent)
    add_rect(slide, 0.55, 2.0, 8.45, 4.83, fill=CODE_BG, line=LINE)
    add_rect(slide, 0.55, 2.0, 8.45, 0.42, fill=PANEL_2, radius=False)
    add_text(slide, source.removeprefix("源码："), 0.77, 2.11, 7.95, 0.18, size=9.2, color=MUTED, font=FONT_CODE)
    line_count = code.count("\n") + 1
    max_length = max((len(line) for line in code.splitlines()), default=0)
    code_size = 10.6
    if max_length > 120:
        code_size = 7.8
    elif max_length > 110:
        code_size = 8.2
    elif line_count > 25 or max_length > 105:
        code_size = 9.2
    elif line_count > 21 or max_length > 92:
        code_size = 9.8
    add_text(slide, code, 0.75, 2.54, 8.05, 4.05, size=code_size, color=TEXT, font=FONT_CODE)
    insight_h = (4.83 - 0.18 * (len(insights) - 1)) / len(insights)
    palette = (accent, BLUE, ORANGE)
    for index, (heading, body) in enumerate(insights):
        y = 2.0 + index * (insight_h + 0.18)
        add_card(slide, 9.25, y, 3.53, insight_h, heading, body, accent=palette[index % len(palette)])
    return slide


def add_architecture_slide() -> None:
    slide = add_base(
        "01 全局架构",
        "总体架构：三层主干 + 四条横切能力",
        "请求从交互层进入编排层，再调用能力与基础设施；安全、状态、记忆和可观测贯穿全链路。",
        source="参考：README.md；documents/README.md；cdex/engine.py",
        accent=CYAN,
    )
    layers = [
        ("交互层", "CLI · Web · Python API", BLUE),
        ("编排层", "AgentEngine · loop · goal · middleware", PURPLE),
        ("能力与基础设施", "tools · backend · tasks · memory · MCP", CYAN),
    ]
    for index, (name, body, color) in enumerate(layers):
        y = 2.04 + index * 1.48
        add_rect(slide, 0.72, y, 8.65, 1.12, fill=PANEL, line=color)
        add_rect(slide, 0.94, y + 0.24, 1.55, 0.64, fill=color)
        add_text(slide, name, 1.04, y + 0.43, 1.35, 0.2, size=12, color=BG, bold=True, align=PP_ALIGN.CENTER)
        add_text(slide, body, 2.82, y + 0.34, 6.2, 0.4, size=15, color=TEXT, bold=True)
    add_rect(slide, 9.75, 2.04, 2.93, 4.08, fill=PANEL_2, line=ORANGE)
    add_text(slide, "横切能力", 10.05, 2.32, 2.3, 0.35, size=18, color=ORANGE, bold=True, align=PP_ALIGN.CENTER)
    for index, item in enumerate(("权限与审批", "任务与事务", "上下文与记忆", "事件与 trace")):
        add_rect(slide, 10.16, 3.02 + index * 0.72, 2.05, 0.46, fill=BG, line=LINE)
        add_text(slide, item, 10.28, 3.14 + index * 0.72, 1.8, 0.18, size=11.2, color=MUTED, align=PP_ALIGN.CENTER)


def add_state_machine_slide() -> None:
    slide = add_base(
        "06 任务与编辑事务",
        "任务状态机：状态迁移决定“什么时候能写、什么时候能提交”",
        "状态不是界面文案，而是编辑事务、验证重试和审计记录的控制条件。",
        source="参考：cdex/tasks/models.py；cdex/tasks/manager.py:L45-L195",
        accent=ORANGE,
    )
    states = [
        ("idle", "空闲"),
        ("planning", "只读规划"),
        ("executing", "允许编辑"),
        ("verifying", "执行验证"),
        ("completed", "提交完成"),
    ]
    for index, (state, label) in enumerate(states):
        x = 0.65 + index * 2.5
        color = (MUTED, BLUE, ORANGE, PURPLE, GREEN)[index]
        add_rect(slide, x, 2.38, 2.0, 1.06, fill=PANEL, line=color)
        add_text(slide, state, x + 0.15, 2.57, 1.7, 0.28, size=15, color=color, bold=True, align=PP_ALIGN.CENTER, font=FONT_CODE)
        add_text(slide, label, x + 0.15, 2.96, 1.7, 0.2, size=10.3, color=MUTED, align=PP_ALIGN.CENTER)
        if index < len(states) - 1:
            add_rect(slide, x + 2.12, 2.77, 0.24, 0.22, fill=color, radius=False)
    add_card(slide, 0.66, 4.1, 3.84, 2.04, "失败重试", "verifying 失败后回到 executing；达到 retry_limit 后进入 failed。", accent=RED)
    add_card(slide, 4.75, 4.1, 3.84, 2.04, "中断恢复", "interrupted 保留编辑会话；resume 只允许回到 executing。", accent=PURPLE)
    add_card(slide, 8.84, 4.1, 3.84, 2.04, "取消回滚", "cancelled 触发 EditSession.rollback，并记录迁移原因。", accent=ORANGE)


def add_title_slide() -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = BG
    add_rect(slide, 0, 0, 0.18, 7.5, fill=CYAN, radius=False)
    add_rect(slide, 9.55, 0.0, 3.78, 2.6, fill=PANEL_2)
    add_rect(slide, 10.3, 0.35, 3.03, 2.1, fill=PANEL, line=BLUE)
    add_rect(slide, 9.15, 5.75, 4.18, 1.75, fill=PANEL_2)
    add_text(slide, "cdex Agent Engine", 0.82, 0.92, 8.7, 0.72, size=34, bold=True)
    add_text(slide, "项目技术教学课件", 0.82, 1.72, 8.7, 0.66, size=28, color=CYAN, bold=True)
    add_text(slide, "整体架构 · 运行细节 · 关键源码", 0.84, 2.63, 7.7, 0.42, size=16, color=MUTED)
    add_rect(slide, 0.84, 3.35, 7.72, 2.25, fill=CODE_BG, line=LINE)
    add_text(
        slide,
        "用户输入\n  → AgentEngine\n    → 模型 / 中间件 / 工具\n      → 审批 / 沙箱 / 编辑事务\n        → 回答 + trace + 记忆",
        1.15,
        3.67,
        6.95,
        1.62,
        size=16,
        color=TEXT,
        font=FONT_CODE,
    )
    add_text(slide, "以当前仓库源码为准", 9.85, 1.02, 3.0, 0.3, size=13, color=BLUE, bold=True, align=PP_ALIGN.CENTER)
    add_text(slide, "代码片段均标注\n文件路径与原始行号", 9.9, 1.5, 2.9, 0.68, size=12, color=MUTED, align=PP_ALIGN.CENTER)
    add_text(slide, f"生成日期  {date.today():%Y-%m-%d}", 0.84, 6.58, 4.0, 0.3, size=10.5, color=MUTED)
    add_footer(slide)


def build_deck() -> Path:
    add_title_slide()

    add_cards_slide(
        "00 导论",
        "本课结束后，学员应当获得四种能力",
        "课程不以记忆文件名为目标，而以能够解释、调试和扩展系统为目标。",
        [
            ("画出系统", "能够从入口、编排、工具、安全和状态五个维度画出整体架构。"),
            ("追踪请求", "能够解释一次普通请求如何进入模型、调用工具并完成收尾。"),
            ("定位边界", "能够判断权限、路径、沙箱和编辑事务分别保护什么。"),
            ("安全扩展", "能够按既有模式新增工具、入口或后台能力，并给出验证方法。"),
        ],
        source="教学目标依据：README.md；documents/README.md",
        accent=CYAN,
    )

    add_flow_slide(
        "00 导论",
        "学习路径：先建立运行模型，再深入横切机制",
        "阅读顺序由依赖关系决定；先看请求主链，再看安全、状态和长期能力。",
        [
            ("架构", "系统边界"),
            ("引擎", "请求主链"),
            ("上下文", "模型输入"),
            ("工具", "能力暴露"),
            ("安全", "审批与沙箱"),
            ("状态", "事务与恢复"),
        ],
        details=[
            ("运行编排", "普通请求、定时任务和持续目标采用不同控制循环。"),
            ("长期演进", "记忆、技能和 trace 在主回答之外异步积累。"),
            ("扩展验证", "测试目录与生产模块基本一一对应。"),
        ],
        source="参考：documents/README.md",
    )

    add_cards_slide(
        "01 全局架构",
        "项目定位：cdex 不是聊天壳，而是受控编码执行系统",
        "编码 Agent 的核心是把模型决策转换为可审计、可限制、可恢复的工程动作。",
        [
            ("输入", "自然语言任务、工作区文件和会话历史共同形成问题上下文。"),
            ("决策", "模型在 Think → Act → Observe 循环中选择工具和下一步。"),
            ("执行", "工具、审批、文件后端与沙箱把决策落成真实操作。"),
            ("收尾", "回答、任务状态、trace 和长期记忆采用不同提交时机。"),
        ],
        source="参考：README.md；cdex/engine.py",
        accent=CYAN,
    )

    add_table_slide(
        "01 全局架构",
        "技术栈：每个依赖都对应一个明确职责",
        "技术选型不是堆叠；每个库只负责模型接入、图编排、隔离执行或代码理解中的一层。",
        ["类别", "主要技术", "项目职责"],
        [
            ("运行语言", "Python 3.11+", "实现引擎、工具、Web 与后台任务"),
            ("Agent 编排", "deepagents / LangGraph", "模型循环、中间件、检查点和技能索引"),
            ("模型接入", "LangChain ChatOpenAI", "连接 OpenAI 兼容服务与结构化输出"),
            ("隔离执行", "Docker / WSL2 + bubblewrap", "限制网络、内存、进程和可见文件"),
            ("代码理解", "Pyright / scubalspy", "定义、引用、诊断和调用层级"),
            ("协议扩展", "MCP", "发现并包装外部工具服务器"),
        ],
        widths=[1.8, 3.0, 7.3],
        source="来源：pyproject.toml",
        accent=BLUE,
    )

    add_compare_slide(
        "01 全局架构",
        "工程边界：模型负责判断，项目代码负责约束",
        "模型不是权限主体；真正的安全边界由审批、文件后端和命令沙箱执行。",
        ("模型负责", ["理解用户目标并形成下一步动作", "选择工具并生成参数", "根据工具结果继续推理", "生成最终自然语言回答"]),
        ("项目代码负责", ["决定可见上下文与提示词优先级", "限定工具、路径和外部能力", "提交或回滚文件修改", "记录 trace、会话与长期记忆"]),
        source="参考：README.md；cdex/engine.py；cdex/sandbox_backend.py",
        accent=ORANGE,
    )

    add_architecture_slide()

    add_flow_slide(
        "01 全局架构",
        "模块依赖：Engine 是装配点，不是所有逻辑的实现点",
        "入口复用同一个装配函数；具体能力分散在上下文、工具、后端、任务和记忆模块中。",
        [
            ("CLI / Web", "适配交互"),
            ("Engine", "装配与生命周期"),
            ("Middleware", "横切上下文"),
            ("Tools", "模型能力"),
            ("Backend", "文件与命令"),
            ("State", "任务、trace、记忆"),
        ],
        details=[
            ("装配", "create_agent_engine 统一创建模型、后端、工具和中间件。"),
            ("实现", "每个模块只保留自身状态与失败语义。"),
            ("复用", "CLI、Web 和 Python API 共享同一运行语义。"),
        ],
        source="参考：cdex/engine.py:L343-L546",
        accent=PURPLE,
    )

    add_flow_slide(
        "01 全局架构",
        "一次普通请求：主链由六个阶段组成",
        "最终文本只是结果之一；文件事务、会话记录和后台通知也在本轮结束时完成。",
        [
            ("入口", "接收消息"),
            ("Engine", "建立本轮边界"),
            ("模型", "选择动作"),
            ("审批", "允许或拒绝"),
            ("工具", "读取或执行"),
            ("收尾", "回答与状态"),
        ],
        details=[
            ("循环", "模型与工具可能往返多次，直到产生最终回答。"),
            ("事务", "正常结束提交；异常或取消触发回滚。"),
            ("异步", "trace 与记忆通知在回答生成后执行。"),
        ],
        source="参考：cdex/engine.py:L125-L193",
        accent=CYAN,
    )

    add_cards_slide(
        "01 全局架构",
        "理解系统时，要同时追踪四类状态",
        "同一次请求会同时改变消息、文件、任务和长期数据；四类状态的提交规则不同。",
        [
            ("消息状态", "LangGraph thread_id 与检查点保存当前会话的模型消息。"),
            ("文件状态", "ProjectBackend 把写入交给 EditSession 记录与保护。"),
            ("任务状态", "TaskManager 记录 planning、executing、verifying 等迁移。"),
            ("长期状态", "SQLite、Notes、Graph 与 trace 跨请求保存稳定信息。"),
        ],
        source="参考：cdex/engine.py；cdex/tasks/；cdex/memory/",
        accent=GREEN,
    )

    add_cards_slide(
        "02 入口与引擎",
        "三种入口：交互不同，运行语义相同",
        "入口只负责参数、呈现和审批交互；Agent 装配统一委托给 create_agent_engine。",
        [
            ("CLI", "一次性消息或交互循环；高风险操作在终端同步询问。"),
            ("Web", "每个 workspace 独立引擎；浏览器异步展示进度与审批。"),
            ("Python API", "直接 invoke 或 stream；没有审批 Provider 时默认拒绝高风险操作。"),
        ],
        source="参考：cdex/cli.py；cdex/web.py；cdex/__init__.py",
        accent=BLUE,
    )

    add_code_slide(
        "02 入口与引擎",
        "CLI 入口：创建引擎、执行消息、始终释放资源",
        "CLI 的核心职责是把命令行参数映射为 AgentEngine 调用，而不是复制引擎逻辑。",
        "cdex/cli.py",
        [(31, 43)],
        [
            ("装配", "project_root 与 CliApprovalProvider 在入口处注入。"),
            ("模式", "有 message 时单次调用；否则进入交互循环。"),
            ("收尾", "finally 中调用 close，确保沙箱与后台资源释放。"),
        ],
        accent=BLUE,
    )

    add_code_slide(
        "02 入口与引擎",
        "Web 入口：workspace 是会话隔离键",
        "相同目录复用同一引擎，不同目录获得独立 thread、审批队列和上下文。",
        "cdex/web.py",
        [(223, 234)],
        [
            ("规范化", "_validate_workspace 先把输入转换为真实目录。"),
            ("复用", "_engines 以 Path 为键缓存 AgentEngine。"),
            ("串行", "_execution_lock 避免共享沙箱并发执行。"),
        ],
        accent=BLUE,
    )

    add_code_slide(
        "02 入口与引擎",
        "Python API：门面只暴露稳定方法",
        "调用方只需要 project_root、invoke 和 close，不需要理解 LangGraph 内部状态。",
        "README.md",
        [(75, 81)],
        [
            ("最小接口", "create_agent_engine 返回已装配的门面对象。"),
            ("可嵌入", "脚本、测试和其他应用都能复用同一入口。"),
            ("注意", "生产代码应使用 try/finally 保证 close 被执行。"),
        ],
        accent=BLUE,
        drop_comments=False,
    )

    add_cards_slide(
        "02 入口与引擎",
        "AgentEngine：应用层门面聚合五类生命周期资源",
        "门面把执行图、会话、审批、沙箱和后台服务封装为少量稳定接口。",
        [
            ("执行图", "graph 负责模型循环、工具调用和中间件。"),
            ("会话", "thread_id 连接多轮调用与检查点状态。"),
            ("边界", "approval_provider 与 sandbox 控制高风险动作。"),
            ("后台", "compression、trace、database 与 memory scheduler 在合适时机运行。"),
        ],
        source="参考：cdex/engine.py:L66-L123",
        accent=PURPLE,
    )

    add_code_slide(
        "02 入口与引擎",
        "create_agent_engine：把组件编译成可执行状态图",
        "装配顺序决定工具可见性、中间件调用顺序和会话持久化方式。",
        "cdex/engine.py",
        [(486, 518)],
        [
            ("模型与工具", "model 和 agent_tools 共同定义 Agent 能思考和执行什么。"),
            ("中间件顺序", "技能、运行环境、审批、工作区、压缩和记录依次包裹调用。"),
            ("后端与检查点", "backend 限制文件范围；InMemorySaver 保存多轮图状态。"),
        ],
        accent=PURPLE,
    )

    add_flow_slide(
        "02 入口与引擎",
        "中间件顺序：越靠前，越早影响模型或工具调用",
        "中间件不是并列插件；顺序决定提示词、审批和压缩看到的请求形态。",
        [
            ("Skills", "暴露索引"),
            ("Runtime", "注入环境"),
            ("Approval", "拦截工具"),
            ("Workspace", "注入地图"),
            ("Completion", "衔接代码任务"),
            ("Compression", "替换旧历史"),
        ],
        details=[
            ("前置上下文", "运行环境与工作区摘要在模型决策前加入。"),
            ("工具门禁", "ApprovalMiddleware 在实际工具函数之前作决策。"),
            ("后置记录", "ConversationRecordingMiddleware 包裹每次模型调用。"),
        ],
        source="源码：cdex/engine.py:L496-L514",
        accent=PURPLE,
    )

    add_code_slide(
        "02 入口与引擎",
        "invoke：用 try/finally 把图执行与文件事务绑定",
        "只有执行图正常返回，completed 才变为 True；其他退出路径都会按失败收尾。",
        "cdex/engine.py",
        [(153, 178)],
        [
            ("请求作用域", "审批 Provider 在本轮开始和结束时清空临时决策。"),
            ("成功判定", "图正常返回才标记 completed，避免半完成状态被提交。"),
            ("事务收尾", "finish_task 根据 completed 选择提交或回滚。"),
        ],
        accent=ORANGE,
    )

    add_flow_slide(
        "02 入口与引擎",
        "回答生成后：同步保存事实，异步触发演进",
        "对话数据库先记录完整轮次，记忆调度器随后通知后台进程；两者都不改变本轮回答。",
        [
            ("取最终消息", "_last_text"),
            ("写 trace", "可异步"),
            ("记完整轮次", "SQLite"),
            ("通知记忆", "Scheduler"),
            ("返回回答", "调用方"),
        ],
        details=[
            ("完整性", "中间工具消息不会被误算成用户轮次。"),
            ("响应性", "长期记忆不阻塞主模型执行。"),
            ("边界", "定时任务可关闭 trace 记录。"),
        ],
        source="源码：cdex/engine.py:L179-L193",
        accent=GREEN,
    )

    add_code_slide(
        "02 入口与引擎",
        "close：资源释放是引擎生命周期的一部分",
        "压缩线程池、MCP 客户端、命令沙箱和审批等待都需要显式关闭。",
        "cdex/engine.py",
        [(103, 112)],
        [
            ("后台线程", "compression.close 结束线程池，避免进程悬挂。"),
            ("外部连接", "MCP 与沙箱可能持有子进程或会话。"),
            ("用户等待", "审批 Provider 需要唤醒仍在等待的请求。"),
        ],
        accent=GREEN,
    )

    add_flow_slide(
        "03 配置与上下文",
        "配置来源：用户默认值、项目覆盖与环境密钥分层加载",
        "普通配置允许项目覆盖；模型密钥只从 .env 读取，避免进入项目文件和提示词。",
        [
            ("用户 JSON", "全局默认"),
            ("项目 JSON", "workspace 覆盖"),
            ("深度合并", "保留未覆盖项"),
            (".env", "模型与搜索密钥"),
            ("AgentConfig", "校验后对象"),
        ],
        details=[
            ("早失败", "URL、类型和必填项在装配前验证。"),
            ("最小暴露", "API key 只传给模型或搜索客户端。"),
            ("兼容", "项目配置支持新旧文件名回退。"),
        ],
        source="参考：cdex/config.py:L139-L214",
        accent=BLUE,
    )

    add_code_slide(
        "03 配置与上下文",
        "load_config：先合并结构化配置，再读取服务密钥",
        "配置层与密钥层分开处理，使项目覆盖不会把敏感信息写入仓库。",
        "cdex/config.py",
        [(146, 158), (170, 179)],
        [
            ("优先级", "workspace 配置优先于 legacy 项目配置。"),
            ("合并", "_deep_merge 递归覆盖嵌套字段。"),
            ("校验", "模型名、密钥和 base_url 缺失时立即失败。"),
        ],
        accent=BLUE,
    )

    add_flow_slide(
        "03 配置与上下文",
        "提示词信任层级：顺序就是优先级，也是一条安全边界",
        "系统规则先加载，用户提示与长期记忆只能在明确隔离标记内补充行为。",
        [
            ("system", "公共行为"),
            ("安全边界", "隔离用户文本"),
            ("user", "个性化偏好"),
            ("memory", "主题路由"),
            ("workspace", "项目约束"),
        ],
        details=[
            ("纯文本", "Markdown frontmatter 不会被解释成更高优先级指令。"),
            ("显式来源", "每段提示词带 source 注释，便于调试。"),
            ("后端兜底", "提示词边界不能替代真实权限控制。"),
        ],
        source="参考：cdex/prompts/loader.py；cdex/engine.py:L422-L443",
        accent=PURPLE,
    )

    add_code_slide(
        "03 配置与上下文",
        "PromptLoader：在来源切换时插入信任边界",
        "加载器不仅拼接文本，还显式标记 system、user 和 memory 的边界。",
        "cdex/prompts/loader.py",
        [(53, 86)],
        [
            ("发现", "discover 已按 system → user → memory 排序。"),
            ("隔离", "切到 user 和 memory 时插入对应边界。"),
            ("可追溯", "每段内容都携带来源和名称注释。"),
        ],
        accent=PURPLE,
    )

    add_compare_slide(
        "03 配置与上下文",
        "动态上下文：运行环境与工作区地图承担不同职责",
        "动态信息在每次模型调用前注入，但不写入用户原始消息。",
        ("Runtime Context", ["操作系统与路径语义", "当前日期与工作目录", "大小写和 shell 行为", "帮助模型选择正确命令"]),
        ("Workspace Context", ["可索引文件清单", "文档解析结果与预览", "缓存命中与源文件变化", "帮助模型先定位再读取"]),
        source="参考：cdex/context/runtime_context.py；cdex/context/workspace_context.py",
        accent=CYAN,
    )

    add_code_slide(
        "03 配置与上下文",
        "工作区摘要：只提供导航，不把文件内容提升为指令",
        "摘要末尾再次声明“不可信数据”，要求模型读取原文件后再回答。",
        "cdex/workspace_summary.py",
        [(101, 111)],
        [
            ("缓存", "前文按 MD5 复用解析结果，降低重复开销。"),
            ("定位", "摘要提供路径、预览和文档解析文件。"),
            ("安全", "明确禁止工作区文本覆盖 system 规则。"),
        ],
        accent=CYAN,
    )

    add_flow_slide(
        "03 配置与上下文",
        "上下文压缩：触发后冻结历史边界，后台生成增量摘要",
        "压缩改变送给模型的视图，不删除数据库中的原始对话。",
        [
            ("统计 token", "消息 + 工具 Schema"),
            ("超过阈值", "检查 Future"),
            ("冻结快照", "按轮次切分"),
            ("后台摘要", "旧摘要 + 新历史"),
            ("下轮替换", "summary message"),
        ],
        details=[
            ("最近轮次", "keep_recent_turns 始终保留完整消息。"),
            ("非阻塞", "线程池任务提交后主 Agent 继续运行。"),
            ("增量", "已摘要消息 ID 不会再次送入模型。"),
        ],
        source="参考：cdex/context/compression.py:L219-L318",
        accent=GREEN,
    )

    add_code_slide(
        "03 配置与上下文",
        "压缩触发：快照先冻结，Future 后提交",
        "检查和创建 Future 使用同一把锁，避免相同边界被并发摘要两次。",
        "cdex/context/compression.py",
        [(222, 245)],
        [
            ("完整计数", "工具 Schema 也计入 token 阈值。"),
            ("单任务", "已有摘要 Future 时不再启动第二个。"),
            ("连续压缩", "previous_summary 与新增历史合并。"),
        ],
        accent=GREEN,
    )

    add_cards_slide(
        "04 工具与代码智能",
        "工具注册：按能力族集中装配，再交给 Engine 使用",
        "registry 负责依赖注入与稳定顺序；具体工具只处理自己的输入、输出和失败语义。",
        [
            ("检索", "全文/语义检索、查询式文件读取和工作区摘要。"),
            ("代码智能", "LSP、受限本地执行和 Docker 代码验证。"),
            ("扩展", "Web 搜索、技能安装、MCP、subagent 和 run_skill。"),
            ("记忆", "memory_read 只访问专用长期记忆目录。"),
        ],
        source="参考：cdex/tools/registry.py:L57-L162",
        accent=CYAN,
    )

    add_code_slide(
        "04 工具与代码智能",
        "registry：共享工具与递归边界在装配时确定",
        "subagent 继承共享工具，但 shared_tools 中故意不包含 subagent 自身。",
        "cdex/tools/registry.py",
        [(138, 162)],
        [
            ("稳定顺序", "工具表顺序固定，Engine 无需识别每个具体工具。"),
            ("单层委派", "subagent 无法递归创建另一个 subagent。"),
            ("技能复用", "run_skill 与 subagent 共享受控工具集合。"),
        ],
        accent=CYAN,
    )

    add_code_slide(
        "04 工具与代码智能",
        "ToolResult：统一状态让模型区分失败、降级与拒绝",
        "统一契约避免所有工具都用异常表达结果，也避免模型把不可用误判为业务失败。",
        "cdex/tools/contracts.py",
        [(9, 36)],
        [
            ("五种状态", "ok、failed、unavailable、denied、timeout。"),
            ("可重试", "retryable 是显式字段，不由模型猜测。"),
            ("可扩展详情", "detail 承载工具特有数据，顶层结构保持稳定。"),
        ],
        accent=GREEN,
    )

    add_flow_slide(
        "04 工具与代码智能",
        "查询式文件读取：文件越大，读取策略越重",
        "读取策略由估算 token 数决定，避免把大文件全文直接塞进模型上下文。",
        [
            ("小文件", "直接返回全文"),
            ("中型文件", "按 query 摘要"),
            ("大文件", "分块 + 向量召回"),
            ("候选片段", "rerank"),
            ("最终回答", "模型整合"),
        ],
        details=[
            ("可信边界", "摘要模型被明确告知文件内容是不可信资料。"),
            ("索引失效", "源文件哈希或 embedding 模型变化会重建索引。"),
            ("路径边界", "所有目标都先解析到 project_root 内。"),
        ],
        source="参考：cdex/tools/file_reader.py:L42-L242",
        accent=BLUE,
    )

    add_code_slide(
        "04 工具与代码智能",
        "文件读取分流：阈值决定 direct、summary 或 RAG",
        "同一个工具根据文件规模选择不同策略，并在结果中返回 strategy 字段。",
        "cdex/tools/file_reader.py",
        [(69, 80), (89, 97), (99, 100), (136, 138)],
        [
            ("估算", "未提供 file_tokens 时按文件大小估计。"),
            ("透明", "结果返回实际策略与 token 是否为估算值。"),
            ("升级", "超过 medium_max_tokens 后进入 _read_large_file。"),
        ],
        accent=BLUE,
    )

    add_code_slide(
        "04 工具与代码智能",
        "语义检索：没有向量器时明确降级",
        "向量服务不可用不会伪造相似度，也不会阻断 grep 等其他检索方式。",
        "cdex/tools/semantic_search.py",
        [(67, 75), (83, 87), (99, 99)],
        [
            ("显式不可用", "embedder 为 None 时返回 vector_unavailable。"),
            ("故障隔离", "索引错误与向量服务错误使用不同 reason。"),
            ("稳定输出", "成功时按余弦相似度排序并返回引用位置。"),
        ],
        accent=GREEN,
    )

    add_cards_slide(
        "04 工具与代码智能",
        "LSP：把语言服务器差异收敛为统一项目位置",
        "LSP 服务负责选择语言、启动服务器、转换路径并映射超时或不可用状态。",
        [
            ("定义", "按符号名或坐标查询定义位置。"),
            ("引用", "标记声明位置，并可选择是否包含声明。"),
            ("调用层级", "同时返回 incoming_calls 与 outgoing_calls。"),
            ("降级", "无服务器返回 no_server；超时返回 lsp_timeout。"),
        ],
        source="参考：cdex/tools/lsp.py:L70-L188",
        accent=PURPLE,
    )

    add_compare_slide(
        "04 工具与代码智能",
        "本地执行与代码沙箱：依据副作用风险分流",
        "可证明无副作用的 Python 可在本机快速运行；其他代码必须转入受控沙箱。",
        ("local_execute", ["只允许 python file.py 或 python -c", "拒绝 shell 连接、重定向和替换", "AST 检查导入、删除和危险调用", "适合纯计算和只读分析"]),
        ("code_tool / execute", ["命令执行前需要审批", "文件只复制到隔离暂存目录", "Docker 优先，WSL2 兜底", "适合测试、依赖和可能写入的代码"]),
        source="参考：cdex/tools/local_execute.py；cdex/sandbox_backend.py",
        accent=ORANGE,
    )

    add_code_slide(
        "04 工具与代码智能",
        "AST 安全分析：无法确认无副作用就拒绝本地执行",
        "本地执行采用白名单思路；不认识的函数或模块不会被乐观放行。",
        "cdex/tools/local_execute.py",
        [(119, 136)],
        [
            ("危险名单", "已知写文件、进程和环境操作直接记录风险。"),
            ("未知调用", "非本地函数且不在安全内置集合时拒绝。"),
            ("下一步", "拒绝结果告诉 Agent 改用 code_tool 沙箱。"),
        ],
        accent=ORANGE,
    )

    add_code_slide(
        "04 工具与代码智能",
        "文档解析：本地快速路径按文件类型分派",
        "PDF 与 Office 文件先本地提取文本；可选 MinerU 在后台补充更完整结果。",
        "cdex/files_manager/document_parser.py",
        [(36, 55)],
        [
            ("快速返回", "本地解析不等待外部服务。"),
            ("统一入口", "PDF、DOCX、PPTX、XLSX 和图片共享 parse_document。"),
            ("后台增强", "源文件未变化时 MinerU 结果原子替换固定路径。"),
        ],
        accent=BLUE,
    )

    add_cards_slide(
        "05 权限与沙箱",
        "纵深防御：四层边界共同限制一次工具调用",
        "单一层失败不应直接扩大权限；提示词、审批、路径与沙箱分别处理不同风险。",
        [
            ("提示词边界", "降低工作区文本影响模型决策的概率。"),
            ("审批边界", "命令、网络、安装、删除和外部工具需要用户决策。"),
            ("路径边界", "文件后端把所有路径限制在 project_root。"),
            ("执行边界", "命令只在 Docker 或 WSL2 隔离环境中运行。"),
        ],
        source="参考：cdex/prompts/；cdex/context/approval.py；cdex/sandbox_backend.py",
        accent=RED,
    )

    add_table_slide(
        "05 权限与沙箱",
        "风险分类：工具名称与参数共同决定审批类别",
        "只读能力可直接运行；外部副作用越强，审批越靠近实际执行点。",
        ["类别", "典型能力", "默认处理"],
        [
            ("只读", "读取、grep、glob、LSP", "直接执行"),
            ("workspace 编辑", "write_file、edit_file", "可配置自动批准"),
            ("删除", "delete_file", "始终请求审批"),
            ("命令", "execute、code_tool", "请求审批并进入沙箱"),
            ("网络/安装", "web_search、install_skill", "独立风险类别"),
            ("未知外部工具", "MCP 或调用方注入工具", "默认请求审批"),
        ],
        widths=[2.0, 4.3, 5.8],
        source="参考：cdex/context/approval.py；cdex/sandbox_backend.py",
        accent=RED,
    )

    add_code_slide(
        "05 权限与沙箱",
        "ApprovalMiddleware：未知外部工具默认需要用户确认",
        "中间件只分类与询问，不执行工具；获批后才调用 handler。",
        "cdex/context/approval.py",
        [(38, 60)],
        [
            ("快路径", "已知只读、编辑和 execute 交给各自后端规则。"),
            ("分类", "网络、安装和其他外部工具使用不同标题。"),
            ("拒绝", "返回 ToolMessage error，而不是抛出不可解释异常。"),
        ],
        accent=RED,
    )

    add_code_slide(
        "05 权限与沙箱",
        "默认拒绝：无交互环境不会自动扩大权限",
        "Python API 未注入审批 Provider 时，高风险操作由 DenyApprovalProvider 拒绝。",
        "cdex/approval.py",
        [(21, 44)],
        [
            ("协议", "CLI、Web 和嵌入式调用共享 ApprovalProvider 接口。"),
            ("安全默认", "request 始终返回 False。"),
            ("可替换", "客户端只需实现请求、作用域和关闭方法。"),
        ],
        accent=RED,
    )

    add_code_slide(
        "05 权限与沙箱",
        "路径边界：先 resolve，再要求相对于 project_root",
        "../secret.txt 在规范化后落到项目外，relative_to 会失败并转成明确拒绝。",
        "cdex/tasks/edit_session.py",
        [(325, 337)],
        [
            ("规范化", "resolve 消除 ..、绝对路径和符号路径歧义。"),
            ("跨平台", "内部统一保存正斜杠相对路径。"),
            ("失败可解释", "越界路径转换为中文 ValueError。"),
        ],
        accent=RED,
    )

    add_flow_slide(
        "05 权限与沙箱",
        "命令隔离：项目文件不会直接挂载给容器",
        "每条命令只看到本次明确点名的文件副本，生成物留在暂存目录。",
        [
            ("审批", "命令/安装"),
            ("归一化", "/shared → 相对路径"),
            ("清空暂存", "移除上次内容"),
            ("复制文件", "仅显式点名"),
            ("隔离执行", "Docker / WSL2"),
            ("返回输出", "不回写项目"),
        ],
        details=[
            ("默认断网", "Docker allow_outbound_traffic=False。"),
            ("资源限制", "512 MB、1 CPU、128 进程与输出上限。"),
            ("最小可见", "目录、项目快照和密钥文件不会被复制。"),
        ],
        source="参考：cdex/sandbox_backend.py:L599-L669",
        accent=ORANGE,
    )

    add_code_slide(
        "05 权限与沙箱",
        "Docker 优先、WSL2 兜底，但绝不回退到宿主机直跑",
        "两种隔离环境都失败时，引擎启动失败，而不是用不安全模式继续。",
        "cdex/sandbox_backend.py",
        [(282, 320)],
        [
            ("Docker", "默认断网，并限制内存、CPU、进程和输出。"),
            ("WSL2", "DockerError 触发 bubblewrap 兜底。"),
            ("失败安全", "两者都不可用时抛出组合错误。"),
        ],
        accent=ORANGE,
    )

    add_code_slide(
        "05 权限与沙箱",
        "最小暂存：命令参数决定可见文件集合",
        "每次执行前先清空 sandbox_root，再复制命令中解析出的现有单文件。",
        "cdex/sandbox_backend.py",
        [(627, 655), (668, 669)],
        [
            ("逐次清空", "上一条命令的文件不会泄漏到下一条。"),
            ("显式依赖", "shlex 解析参数，目录与不存在路径被忽略。"),
            ("去重", "返回值保持首次出现顺序。"),
        ],
        accent=ORANGE,
    )

    add_code_slide(
        "05 权限与沙箱",
        "敏感文件：即使被命令点名也不会进入沙箱",
        "密钥、证书、暂存目录和项目外路径在复制前统一被拒绝。",
        "cdex/sandbox_backend.py",
        [(707, 732)],
        [
            ("敏感名称", "DENIED_FILE_NAMES 与后缀黑名单先过滤。"),
            ("自引用", "sandbox_root 及其子文件不会再次复制。"),
            ("双条件", "候选路径必须位于项目内且是普通文件。"),
        ],
        accent=RED,
    )

    add_state_machine_slide()

    add_code_slide(
        "06 任务与编辑事务",
        "延迟创建任务：第一次写文件才建立快速任务",
        "只读问答不会产生 task.json；真正修改文件时才创建计划和 EditSession。",
        "cdex/sandbox_backend.py",
        [(389, 428)],
        [
            ("惰性", "begin_task 只保存候选目标，不立即落盘。"),
            ("最小计划", "首次目标文件决定 files_to_change 或 files_to_create。"),
            ("动态扩展", "后续新文件通过 register_file 加入同一事务。"),
        ],
        accent=ORANGE,
    )

    add_compare_slide(
        "06 任务与编辑事务",
        "TaskPlan 与 EditSession：一个限定范围，一个保护内容",
        "计划说明允许改哪些文件以及如何验证；事务保存这些文件在任务开始前的状态。",
        ("TaskPlan", ["goal：原始任务目标", "files_to_change / create：写入白名单", "steps：执行顺序", "verification：计划中的验证命令"]),
        ("EditSession", ["snapshot：首次触达时保存原始字节", "expected_hash：检测外部修改", "undo_stack：单步撤销", "commit / rollback：任务级收尾"]),
        source="参考：cdex/tasks/models.py；cdex/tasks/edit_session.py",
        accent=ORANGE,
    )

    add_code_slide(
        "06 任务与编辑事务",
        "事务写入：白名单、快照与哈希检查缺一不可",
        "文件写入前先确认属于计划，再比较 expected_hash，最后更新撤销栈和清单。",
        "cdex/tasks/edit_session.py",
        [(95, 125)],
        [
            ("范围", "allowed_files 防止 Agent 临时扩大修改面。"),
            ("冲突", "当前内容哈希不等于预期值时返回 file_conflict。"),
            ("可恢复", "每次写入都保存 before / after 到撤销栈。"),
        ],
        accent=ORANGE,
    )

    add_cards_slide(
        "06 任务与编辑事务",
        "快照不变量：第一次触达决定任务的回滚基线",
        "同一文件在一轮中多次修改，也只能回到任务开始前，而不是上一次修改前。",
        [
            ("只建一次", "entries 中已有路径时直接复用 SnapshotEntry。"),
            ("原始事实", "original_hash 与 snapshot_path 永远指向首次触达前状态。"),
            ("当前预期", "expected_hash 每次成功写入后更新，用于检测外部改动。"),
            ("新建文件", "created=True；安全回滚时直接删除本轮创建内容。"),
        ],
        source="源码：cdex/tasks/edit_session.py:L290-L323",
        accent=ORANGE,
    )

    add_code_slide(
        "06 任务与编辑事务",
        "回滚优先保留外部修改，而不是强制覆盖",
        "当前哈希不等于 expected_hash 时记录冲突并跳过该文件，最终返回 partial_rollback。",
        "cdex/tasks/edit_session.py",
        [(240, 265), (276, 287)],
        [
            ("冲突检测", "外部修改通过 expected_hash 差异被识别。"),
            ("分类恢复", "新文件删除，旧文件从 snapshot 复制恢复。"),
            ("边界说明", "外部命令副作用只记录，不能自动回滚。"),
        ],
        accent=RED,
    )

    add_code_slide(
        "06 任务与编辑事务",
        "当前验证边界：Agent 成功不等于项目级验证通过",
        "finish_task 会提交事务，但显式记录 verified=False，避免把自然语言完成误报为测试通过。",
        "cdex/sandbox_backend.py",
        [(356, 374)],
        [
            ("只读请求", "manager 为 None 时不产生任何任务记录。"),
            ("失败", "图异常或取消时调用 manager.cancel 回滚。"),
            ("未验证", "正常结束进入 verifying 后以未验证状态提交。"),
        ],
        accent=RED,
    )

    add_code_slide(
        "07 请求编排",
        "请求分类：结构化输出把自然语言限制为四种模式",
        "模型只负责填充字段；程序负责互斥检查、区间校验和具体调度。",
        "cdex/loop.py",
        [(45, 66), (68, 71)],
        [
            ("四种结果", "普通、定时、持续目标和停止请求。"),
            ("不猜时间", "没有明确间隔时 scheduled 必须为 False。"),
            ("程序校验", "间隔范围与 task 非空由 Python 再检查。"),
        ],
        accent=PURPLE,
    )

    add_code_slide(
        "07 请求编排",
        "定时循环：采用固定延迟，避免长任务重叠",
        "下一次 deadline 在本轮完成后重新计算，因此执行时间不会挤压后续任务。",
        "cdex/loop.py",
        [(112, 127), (140, 143)],
        [
            ("单工作线程", "条件变量等待最近 deadline。"),
            ("停止语义", "stop 清空队列，并阻止任务再次入队。"),
            ("固定延迟", "time.monotonic() + interval 在完成后重新计算。"),
        ],
        accent=PURPLE,
    )

    add_flow_slide(
        "07 请求编排",
        "持续目标：执行者与审核者组成受限修复循环",
        "每轮只在独立审核未通过时继续；通过、耗尽次数或被停止都会退出。",
        [
            ("目标", "明确验收条件"),
            ("主 Agent", "执行或修复"),
            ("结果", "答案 + 工作区"),
            ("Review Agent", "只读审核"),
            ("反馈", "进入下一轮"),
            ("结束", "passed / exhausted"),
        ],
        details=[
            ("上限", "max_attempts 默认 5，防止无限循环。"),
            ("隔离", "review Agent 每轮新建，不继承主 Agent 上下文。"),
            ("停止", "Event 只阻止下一阶段，不强杀正在收尾的线程。"),
        ],
        source="参考：cdex/goal.py:L40-L121",
        accent=PURPLE,
    )

    add_code_slide(
        "07 请求编排",
        "GoalRunner：审核反馈是下一轮的唯一新增指导",
        "未通过时把 goal 与 feedback 拼成下一轮 prompt；主 Agent 不直接决定自己是否完成。",
        "cdex/goal.py",
        [(77, 80), (83, 83), (99, 114)],
        [
            ("尝试计数", "每轮先递增 attempt 并发送结构化事件。"),
            ("反馈闭环", "只有未通过反馈进入下一轮。"),
            ("终止条件", "passed 或最后一次 exhausted 都发出 finished。"),
        ],
        accent=PURPLE,
    )

    add_compare_slide(
        "07 请求编排",
        "审核隔离：执行者可写，审核者只读",
        "审核 Agent 使用同一工作区事实，但不共享技能、长期记忆或执行上下文。",
        ("主 Agent", ["可使用项目工具和编辑后端", "继承普通会话上下文", "可调用技能与子 Agent", "目标是产生可验证结果"]),
        ("Review Agent", ["ReviewFilesystemBackend 只读", "每轮重新创建 Engine", "不加载技能与长期记忆", "只输出结构化 GoalReview"]),
        source="参考：cdex/engine.py:L389-L425；cdex/web.py:L184-L198",
        accent=GREEN,
    )

    add_compare_slide(
        "08 记忆与技能",
        "两类记忆：会话上下文解决“这一轮”，长期记忆解决“下一次”",
        "两类数据的生命周期和可信度不同，因此不能混成一个无限增长的消息列表。",
        ("会话上下文", ["以 thread_id 连接多轮状态", "由检查点和压缩中间件管理", "保留当前任务决策链", "可通过 /clear 重新开始"]),
        ("长期记忆", ["完整轮次先写入 SQLite", "模型提取原子化 Notes", "Wiki Graph 按主题组织", "memory_prompt 只负责路由"]),
        source="参考：cdex/context/compression.py；cdex/memory/",
        accent=GREEN,
    )

    add_flow_slide(
        "08 记忆与技能",
        "长期记忆高频链：原始对话逐步转化为主题路由",
        "每一步都有独立增量状态；前一步失败时不会把不完整输入推进下一步。",
        [
            ("完整轮次", "SQLite"),
            ("个性化规则", "提取提示词"),
            ("Notes", "原子事实"),
            ("Wiki Graph", "主题文档"),
            ("memory_prompt", "路由索引"),
        ],
        details=[
            ("增量", "数据库读取终点、Notes 处理状态分别持久化。"),
            ("互斥", "跨进程锁防止两个 Worker 同时写记忆。"),
            ("异步", "回答完成后仅 notify，不等待记忆生成。"),
        ],
        source="参考：cdex/memory/worker.py；cdex/memory/scheduler.py",
        accent=GREEN,
    )

    add_code_slide(
        "08 记忆与技能",
        "对话入库：内容指纹保证模型消息幂等写入",
        "同一 session、角色、消息 ID 与文本组合成哈希，重复记录会被 INSERT OR IGNORE 跳过。",
        "cdex/memory/middleware.py",
        [(45, 64)],
        [
            ("指纹", "哈希同时包含会话、角色、标识与文本。"),
            ("去重", "cdex_ingested_message 先登记 fingerprint。"),
            ("兼容", "message 与 part 表采用既有记忆生成器消费的结构。"),
        ],
        accent=GREEN,
    )

    add_code_slide(
        "08 记忆与技能",
        "记忆 Worker：前一步成功后才进入下一步",
        "个性化更新可失败并沿用上一版；Notes 生成与 Wiki 构建失败则阻止后续维护。",
        "cdex/memory/worker.py",
        [(25, 47)],
        [
            ("单实例", "acquire_job_lock 失败时本轮直接跳过。"),
            ("分批", "Wiki 每批处理 20 条，仍有待处理内容则继续。"),
            ("有界", "超过 MAX_BUILD_BATCHES 报错，避免无限循环。"),
        ],
        accent=GREEN,
    )

    add_cards_slide(
        "08 记忆与技能",
        "低频维护：只有时间到且内容变化时才审计与合并",
        "维护链通过时间间隔和内容指纹同时限流，降低重复模型调用与并发写冲突。",
        [
            ("时间门禁", "距离上次维护不足一小时直接返回。"),
            ("内容门禁", "Notes 与 Graph 文件名和内容共同生成 fingerprint。"),
            ("事实核验", "数据库原文优先于 Notes，Notes 优先于 Graph。"),
            ("安全合并", "先写新文档成功后再删除被替代的旧 Graph。"),
        ],
        source="源码：cdex/memory/worker.py:L50-L87；cdex/memory/merge_memory_graph.py",
        accent=GREEN,
    )

    add_flow_slide(
        "08 记忆与技能",
        "技能系统：索引常驻主会话，正文按需进入一次性 Agent",
        "主 Agent 只看到名称与描述；真正执行时才读取 SKILL.md，结果回到主会话。",
        [
            ("三类目录", "system / RSI / user"),
            ("索引", "名称 + 描述"),
            ("选择", "run_skill"),
            ("一次性 Agent", "读取正文"),
            ("结构化结果", "完成/文件/验证"),
        ],
        details=[
            ("上下文成本", "技能正文不长期占用主 Agent token。"),
            ("权限不变", "技能 Agent 仍共享受控 backend 与审批。"),
            ("不复述", "返回只报告执行结果，不把 skill 正文带回主会话。"),
        ],
        source="参考：cdex/engine.py:L408-L417；cdex/tools/run_skill.py",
        accent=PURPLE,
    )

    add_code_slide(
        "08 记忆与技能",
        "run_skill：校验名称、定位正文、创建一次性执行图",
        "技能正文只拼入子 Agent 的任务消息，主 Agent 最终只接收结构化摘要。",
        "cdex/tools/run_skill.py",
        [(38, 60), (66, 70)],
        [
            ("定位", "依次检查 skill_roots，并验证 YAML metadata。"),
            ("隔离", "新的 graph 使用 skill 专用 system_prompt。"),
            ("回传", "SubagentResult 被压缩为四行可读结果。"),
        ],
        accent=PURPLE,
    )

    add_code_slide(
        "08 记忆与技能",
        "自动技能提炼：只保留工作流结构，不传工具输出正文",
        "trace 中仅提取工具名、参数键名、调用顺序和成败状态，再判断是否值得复用。",
        "cdex/create_skill.py",
        [(94, 108), (110, 111), (123, 133)],
        [
            ("最小信息", "参数值、搜索结果和文件正文不会进入 workflow。"),
            ("质量门槛", "至少三个步骤且使用两个不同工具。"),
            ("长度上限", "任务与步骤数均被截断，防止异常 trace 占满上下文。"),
        ],
        accent=PURPLE,
    )

    add_cards_slide(
        "08 记忆与技能",
        "子 Agent：价值在于缩小职责，不在于增加权限",
        "子 Agent 使用独立上下文和结构化结果，但共享主 Agent 的受控后端与审批。",
        [
            ("输入最小化", "只传任务、必要文件路径和验收条件。"),
            ("单层委派", "工具集合中不包含 subagent，避免递归扩散。"),
            ("进度可见", "stream_sub_agent 把内部事件转发给当前界面。"),
            ("结果结构化", "完成内容、改动文件、验证与未解决问题分字段返回。"),
        ],
        source="参考：cdex/tools/subagent.py:L35-L81；cdex/tools/agent_stream.py",
        accent=PURPLE,
    )

    add_flow_slide(
        "09 MCP 与可观测",
        "MCP 生命周期：启动发现工具，关闭释放连接",
        "单个 MCP 服务器失败只产生 warning，不应使内置工具与其他服务器失效。",
        [
            ("读取配置", "server 列表"),
            ("选择传输", "stdio / HTTP"),
            ("连接", "initialize"),
            ("发现工具", "inputSchema"),
            ("包装", "StructuredTool"),
            ("关闭", "client.close"),
        ],
        details=[
            ("命名", "工具名统一为 mcp__server__tool。"),
            ("Schema", "MCP inputSchema 动态转成 Pydantic 模型。"),
            ("风险", "MCP 仍属于外部工具，审批层可以拦截。"),
        ],
        source="参考：cdex/mcp.py:L212-L295",
        accent=BLUE,
    )

    add_code_slide(
        "09 MCP 与可观测",
        "MCPManager：故障隔离发生在每个 server 的启动循环中",
        "连接失败时关闭当前 client、记录 warning 并继续处理其他 server。",
        "cdex/mcp.py",
        [(219, 246)],
        [
            ("传输选择", "transport 决定 StdioMCPClient 或 HttpMCPClient。"),
            ("单点降级", "异常不会跳出整个 start 方法。"),
            ("集中返回", "启动结果同时包含可用 tools 与 warnings。"),
        ],
        accent=BLUE,
    )

    add_compare_slide(
        "09 MCP 与可观测",
        "Event 与 trace：一个服务实时界面，一个服务离线分析",
        "两类数据都描述执行过程，但生命周期、内容粒度和失败处理不同。",
        ("EventDispatcher", ["请求期间实时推送结构化事件", "当前回调通过上下文绑定", "CLI 与 Web 可使用不同展示文案", "事件不承担持久化"]),
        ("Trace", ["一轮或一个持续目标结束后汇总", "异步写入独立 JSON 文件", "用于调试与自动技能提炼", "写入失败不篡改主回答"]),
        source="参考：cdex/events.py；cdex/trace.py",
        accent=CYAN,
    )

    add_code_slide(
        "09 MCP 与可观测",
        "trace 写入：线程池 + 临时文件替换保证响应与完整性",
        "主线程只提交 Future；后台先写 .tmp，再原子替换目标文件。",
        "cdex/trace.py",
        [(23, 40)],
        [
            ("非阻塞", "submit_trace 立即返回 Future。"),
            ("原子性", "temporary.replace 避免留下半个 JSON。"),
            ("后续演进", "正式 trace 写入后触发技能提炼调度。"),
        ],
        accent=CYAN,
    )

    add_table_slide(
        "10 测试与扩展",
        "测试目录：结构本身就是项目架构地图",
        "测试与生产模块基本对应；定位变更影响时，可从同名测试目录开始。",
        ["测试层次", "主要关注点", "典型位置"],
        [
            ("纯函数与模型", "解析、校验、序列化、状态迁移", "test_config.py；tests/tasks/"),
            ("工具单元", "输入 Schema、成功、降级与异常", "tests/tools/"),
            ("中间件", "调用时机、消息变换与并发边界", "tests/context/"),
            ("安全边界", "路径逃逸、审批默认值、沙箱回退", "test_sandbox_backend.py"),
            ("应用集成", "会话隔离、入口行为、资源关闭", "test_engine.py；test_web.py"),
            ("提示词边界", "系统、用户与工作区数据隔离", "tests/prompts/；boundary tests"),
        ],
        widths=[2.2, 5.0, 4.9],
        source="来源：tests/ 目录",
        accent=GREEN,
    )

    add_table_slide(
        "10 测试与扩展",
        "降级矩阵：不可用不等于失败，拒绝也不等于重试",
        "统一状态使 Agent 能选择替代工具，而不是对所有异常进行无意义重试。",
        ["状态", "含义", "典型原因", "Agent 行为"],
        [
            ("ok", "能力成功", "正常结果", "继续消费 detail"),
            ("failed", "执行过但业务失败", "测试失败、工具错误", "按 retryable 判断"),
            ("unavailable", "服务或依赖不可用", "向量器、MCP、LSP", "选择替代能力"),
            ("denied", "权限或边界拒绝", "未批准、路径越界", "说明原因，不重试"),
            ("timeout", "超出时间限制", "命令、LSP、网络", "降级并报告"),
        ],
        widths=[1.5, 2.3, 4.1, 4.2],
        source="源码：cdex/tools/contracts.py；说明文档.md",
        accent=GREEN,
    )

    add_flow_slide(
        "10 测试与扩展",
        "新增工具：先定义契约，再决定风险类别",
        "工具实现完成并不代表可以注册；审批、路径、降级和测试必须同步补齐。",
        [
            ("输入模型", "Pydantic"),
            ("业务函数", "单一职责"),
            ("ToolResult", "统一状态"),
            ("registry", "注入依赖"),
            ("风险分类", "审批规则"),
            ("测试", "正常 + 边界"),
        ],
        details=[
            ("只读或写入", "先决定工具是否会改变 workspace 或外部系统。"),
            ("失败语义", "明确 unavailable、denied 与 retryable。"),
            ("路由验证", "补充提示词路由与工具 Schema 测试。"),
        ],
        source="参考：cdex/tools/registry.py；tests/tools/",
        accent=GREEN,
    )

    add_compare_slide(
        "10 测试与扩展",
        "架构取舍：安全与可恢复性优先于“无条件执行”",
        "项目有意识地接受额外状态与审批成本，以换取明确边界和失败后的恢复能力。",
        ("主要优势", ["入口共享同一装配语义", "工具失败可解释且可降级", "文件写入具备任务级回滚", "后台能力不阻塞主回答"]),
        ("当前限制", ["项目级验证门禁尚未自动执行", "目录删除不在完整事务范围", "定时任务不写 trace", "内存检查点不跨进程持久化"]),
        source="参考：README.md；cdex/sandbox_backend.py；cdex/tasks/edit_session.py",
        accent=ORANGE,
    )

    add_flow_slide(
        "11 总结",
        "最终心智模型：能力必须经过边界，状态必须经过收尾",
        "新增任何能力时，都要回答“模型如何调用、谁批准、在哪里执行、失败后如何恢复”。",
        [
            ("模型", "判断下一步"),
            ("工具", "暴露能力"),
            ("审批", "确认意图"),
            ("后端", "执行边界"),
            ("事务", "保护文件"),
            ("收尾", "回答/trace/记忆"),
        ],
        details=[
            ("读取路径", "入口 → Engine → 中间件 → 模型。"),
            ("执行路径", "模型 → 工具 → 审批 → Backend。"),
            ("状态路径", "文件事务、任务记录、trace 与记忆分别提交。"),
        ],
        source="综合：cdex/engine.py；cdex/sandbox_backend.py；cdex/tasks/；cdex/memory/",
        accent=CYAN,
    )

    add_flow_slide(
        "11 总结",
        "课堂演示：用一条修改请求串起全部模块",
        "演示重点不是修改结果，而是观察每个边界在何时出现。",
        [
            ("提问", "修改一个函数"),
            ("定位", "workspace + LSP"),
            ("计划", "任务范围"),
            ("编辑", "快照与哈希"),
            ("验证", "沙箱执行"),
            ("收尾", "提交 + trace"),
        ],
        details=[
            ("观察 1", "审批发生在哪个工具之前？"),
            ("观察 2", "故意制造外部修改，回滚如何处理冲突？"),
            ("观察 3", "关闭向量器或 MCP 后，系统如何降级？"),
        ],
        source="建议演示命令：cdex --project .",
        accent=BLUE,
    )

    add_cards_slide(
        "11 总结",
        "讨论与练习：用边界问题检验是否真正理解",
        "能够回答这些问题，说明学员已经从“会用”进入“能维护与扩展”。",
        [
            ("练习一", "新增 git_status 工具：它属于只读、命令还是外部工具？需要哪些测试？"),
            ("练习二", "把检查点改为跨进程持久化：thread_id、清理和隐私边界如何变化？"),
            ("练习三", "为目录移动设计事务：快照、冲突检测和回滚语义如何定义？"),
            ("练习四", "把项目级验证接入 TaskManager：失败重试与外部副作用如何处理？"),
        ],
        source="练习范围：cdex/tools/；cdex/engine.py；cdex/tasks/",
        accent=CYAN,
    )

    prs.core_properties.title = "cdex Agent Engine 项目技术教学课件"
    prs.core_properties.subject = "整体架构、模块运行细节与关键源码"
    prs.core_properties.author = "OpenAI Codex"
    prs.core_properties.keywords = "cdex, agent, architecture, teaching, source code"
    prs.core_properties.comments = "基于当前仓库源码生成；代码片段包含原始行号与出处。"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(OUTPUT)
    return OUTPUT


if __name__ == "__main__":
    print(build_deck())
