"""实现 cdex 的 memory/create_memory_mechanism_docx.py 模块职责，并保持其对外接口集中可测试。"""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "Agent记忆机制汇报.docx"
DIAGRAM = ROOT / "memory_architecture.png"


def font(size=18, bold=False):
    """实现 font 对应的内部处理逻辑。"""
    candidates = [r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
                  r"C:\Windows\Fonts\simhei.ttf"]
    for item in candidates:
        if Path(item).exists(): return ImageFont.truetype(item, size)
    return ImageFont.load_default()


def rounded(draw, box, fill, outline="#D0D7DE", radius=16, width=2):
    """实现 rounded 对应的内部处理逻辑。"""
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def architecture():
    """实现 architecture 对应的内部处理逻辑。"""
    im = Image.new("RGB", (1800, 1050), "white")
    d = ImageDraw.Draw(im)
    title, head, body = font(40, True), font(24, True), font(20)
    d.text((70, 40), "Agent 长期记忆机制总体架构", font=title, fill="#17324D")
    boxes = [
        ((70,150,350,300), "原始对话层", "memory.db\n用户问题 / 工具结果 / Agent 回答", "#EAF3FF"),
        ((460,150,740,300), "记忆提炼层", "generate_memory.py\n抽取稳定事实与偏好", "#E9F8F0"),
        ((850,150,1130,300), "碎片记忆层", "memory/notes\n可追溯 Markdown 条目", "#FFF5D9"),
        ((1240,150,1520,300), "知识组织层", "memory/graph\n主题化 Wiki 网络", "#F5ECFF"),
        ((1240,410,1520,560), "记忆路由层", "memory_prompt.md\n按主题引导 Agent 读取", "#FFECEF"),
        ((1240,690,1520,840), "业务使用层", "其他 Agent\n按需检索、读取、执行", "#EAF3FF"),
        ((460,690,740,840), "事实核验", "audit_memory_graph.py\n数据库原文优先", "#E9F8F0"),
        ((850,690,1130,840), "图谱治理", "merge_memory_graph.py\n识别重复并安全合并", "#FFF5D9"),
    ]
    for box, h, b, color in boxes:
        rounded(d, box, color)
        d.text((box[0]+24, box[1]+22), h, font=head, fill="#17324D")
        d.multiline_text((box[0]+24, box[1]+67), b, font=body, fill="#34495E", spacing=8)
    def arrow(a,b,label=""):
        """实现 arrow 对应的内部处理逻辑。"""
        d.line([a,b], fill="#477998", width=5)
        x,y=b; d.polygon([(x,y),(x-16,y-10),(x-16,y+10)], fill="#477998")
        if label: d.text(((a[0]+b[0])//2-35,a[1]-32),label,font=body,fill="#477998")
    arrow((350,225),(460,225),"增量读取"); arrow((740,225),(850,225),"落盘")
    arrow((1130,225),(1240,225),"归纳去重"); arrow((1380,300),(1380,410),"生成路由")
    arrow((1380,560),(1380,690),"按需读取")
    d.line([(600,690),(600,610),(1380,610),(1380,560)], fill="#4A9D73", width=5)
    d.line([(990,690),(990,625),(1380,625)], fill="#C58A1F", width=5)
    d.text((70,930), "高频链路：原始对话 → 记忆提炼 → 碎片笔记 → Wiki 网络 → Agent 按需检索", font=head, fill="#17324D")
    d.text((70,975), "闲时治理：原文核验纠偏 + 重复主题合并，持续控制准确性与知识膨胀", font=head, fill="#17324D")
    im.save(DIAGRAM)


def shade(cell, color):
    """实现 shade 对应的内部处理逻辑。"""
    tcPr = cell._tc.get_or_add_tcPr(); shd=OxmlElement('w:shd'); shd.set(qn('w:fill'),color); tcPr.append(shd)


def set_cell(cell, text, bold=False, color=None):
    """实现 set_cell 对应的内部处理逻辑。"""
    cell.text=""; p=cell.paragraphs[0]; r=p.add_run(text); r.bold=bold; r.font.size=Pt(9.5)
    if color: r.font.color.rgb=RGBColor.from_string(color)
    cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(doc, headers, rows, widths=None):
    """实现 add_table 对应的内部处理逻辑。"""
    t=doc.add_table(rows=1, cols=len(headers)); t.alignment=WD_TABLE_ALIGNMENT.CENTER; t.style="Table Grid"
    for i,h in enumerate(headers): set_cell(t.rows[0].cells[i],h,True,"FFFFFF"); shade(t.rows[0].cells[i],"315B7D")
    for row in rows:
        cells=t.add_row().cells
        for i,v in enumerate(row): set_cell(cells[i],str(v));
    if widths:
        for row in t.rows:
            for i,w in enumerate(widths): row.cells[i].width=Cm(w)
    return t


def para(doc, text, bold=False):
    """实现 para 对应的内部处理逻辑。"""
    p=doc.add_paragraph(); p.paragraph_format.space_after=Pt(6); p.paragraph_format.line_spacing=1.25
    r=p.add_run(text); r.bold=bold; r.font.size=Pt(10.5); return p


def bullet(doc, text):
    """实现 bullet 对应的内部处理逻辑。"""
    p=doc.add_paragraph(style="List Bullet"); p.paragraph_format.space_after=Pt(3); p.add_run(text); return p


def create_doc():
    """创建并返回配置完成的对象。"""
    architecture(); doc=Document(); sec=doc.sections[0]; sec.top_margin=Cm(1.8); sec.bottom_margin=Cm(1.8); sec.left_margin=Cm(2.1); sec.right_margin=Cm(2.1)
    styles=doc.styles
    styles['Normal'].font.name='微软雅黑'; styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'),'微软雅黑')
    for name,size,color in [('Title',28,'17324D'),('Heading 1',18,'17324D'),('Heading 2',14,'315B7D')]:
        s=styles[name]; s.font.name='微软雅黑'; s._element.rPr.rFonts.set(qn('w:eastAsia'),'微软雅黑'); s.font.size=Pt(size); s.font.color.rgb=RGBColor.from_string(color)
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run("Agent 长期记忆机制建设方案").bold=True; p.runs[0].font.size=Pt(28); p.runs[0].font.color.rgb=RGBColor(23,50,77)
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run("从对话沉淀到可追溯、可治理、按需调用的知识网络").font.size=Pt(15)
    doc.add_paragraph(); p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run().add_picture(str(DIAGRAM),width=Inches(6.8))
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run("汇报材料｜2026年11月").font.size=Pt(10)
    doc.add_page_break()

    doc.add_heading("一、建设背景与核心结论",1)
    para(doc,"传统 Agent 只能依赖当前上下文：会话结束后，用户偏好、项目约束、历史决策容易丢失；若把全部历史对话直接塞入模型，又会造成成本高、噪声大、事实冲突和敏感信息暴露。")
    para(doc,"本机制采用“原始数据留底、LLM 分层提炼、Markdown Wiki 组织、Agent 按需读取、闲时持续治理”的架构，实现长期记忆的增量沉淀与可控使用。",True)
    add_table(doc,["目标","实现方式","管理价值"],[
        ["记得住","增量读取新对话并提炼长期信息","减少重复沟通，保持服务连续性"],
        ["找得到","生成主题 Wiki 与轻量路由提示词","Agent 只读取相关记忆，控制上下文成本"],
        ["说得准","回溯数据库原文进行事实核验","降低归纳偏差和过度推断"],
        ["管得住","来源追溯、敏感信息排除、重复合并","满足治理、审计和知识生命周期要求"],
    ])

    doc.add_heading("二、总体架构",1)
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run().add_picture(str(DIAGRAM),width=Inches(6.7))
    para(doc,"架构分为六层：原始对话、记忆提炼、碎片记忆、知识组织、记忆路由和业务使用；同时设置事实核验、重复合并两条治理支路。原始数据库始终是最高优先级的事实依据。")

    doc.add_heading("三、核心运行机理",1)
    doc.add_heading("3.1 原始数据与增量读取",2)
    para(doc,"系统从 memory.db 的 message 与 part 表读取 role、text、time_created，仅保留非空文本。每次完成处理后，将读取终点写入 memory/state.json；下次只读取终点之后的数据，避免重复调用模型。")
    bullet(doc,"原始数据不被改写，保留完整审计底座。")
    bullet(doc,"访问令牌、刷新令牌、密码等字段不进入记忆。")
    bullet(doc,"增量游标在成功处理批次后推进，避免漏处理。")
    doc.add_heading("3.2 碎片记忆提炼",2)
    para(doc,"generate_memory.py 使用 extract_memory_info.md，把对话提炼为稳定事实、用户知识背景、行为信号和表达偏好。临时路径、寒暄、一次性任务和不确定内容被过滤。每条记忆以独立 Markdown 文件写入 memory/notes，并记录来源时间。")
    doc.add_heading("3.3 Wiki 网络构建",2)
    para(doc,"build_memory_wiki_graph.py 按时间顺序分批读取尚未处理的 Notes，由 LLM 完成主题聚类、去重、抽象和交叉链接，形成 memory/graph 下的 Wiki。每篇 Wiki 保留 source_notes 和 related_wiki，实现结论到来源的双向追溯。")
    doc.add_heading("3.4 Agent 按需检索",2)
    para(doc,"memory/memory_prompt.md 不保存具体事实，只保存“什么任务应读取哪个 Wiki”的路由指令。其他 Agent 先匹配主题，再打开对应 Wiki；需要核验细节时继续读取关联 Wiki 或来源 Note。这样避免把全部记忆塞入上下文。")

    doc.add_heading("四、治理与纠偏机制",1)
    add_table(doc,["治理环节","工作机制","安全措施"],[
        ["事实核验","Graph → Notes → 数据库原文逐级回溯","仅修正明确矛盾；支持 dry-run；原子覆盖"],
        ["重复合并","先用路由摘要发现候选，再读全文二次判断","先写新文件成功后再删除旧文件"],
        ["增量状态","记录数据库终点、已处理 Notes、已核验 Graph","内容未变化自动跳过，降低重复成本"],
        ["来源管理","Wiki 保留来源 Note；Note 保留数据库时间锚点","不得编造路径或来源"],
    ])
    para(doc,"事实优先级固定为：数据库原始文本 > Notes 提炼内容 > Graph 归纳内容。该原则保证知识网络可以持续演进，但不能脱离原始证据。",True)

    doc.add_heading("五、运行调度建议",1)
    add_table(doc,["类型","执行顺序","建议频次","目的"],[
        ["高频流水线","generate_memory.py → build_memory_wiki_graph.py","10分钟至1小时，按业务量配置","及时沉淀新记忆并更新路由"],
        ["闲时核验","audit_memory_graph.py","每周或大量更新后","用数据库原文纠偏"],
        ["闲时整理","merge_memory_graph.py","每周至每月","控制 Wiki 数量和主题重叠"],
    ])
    bullet(doc,"高频任务严格按先提炼 Notes、后构建 Graph 的顺序执行。")
    bullet(doc,"闲时任务建议先核验、后合并；正式执行前先使用 --dry-run。")
    bullet(doc,"Graph 构建支持配置 batch-size，避免一次提交过多文件。")

    doc.add_heading("六、关键数据与文件",1)
    add_table(doc,["位置","作用"],[
        ["memory.db","用户、工具与 Agent 原始对话，是最终事实依据"],
        ["memory/state.json","数据库增量读取终点"],
        ["memory/notes/*.md","LLM 提炼的可追溯碎片记忆"],
        ["memory/graph/*.md","主题化、交叉链接的 Wiki 记忆网络"],
        ["memory/memory_prompt.md","注入其他 Agent 的记忆路由提示词"],
        [".processed_notes.json","已进入 Wiki 网络的 Notes 清单"],
        [".audit_state.json","Wiki 核验状态与内容哈希"],
    ])

    doc.add_heading("七、风险控制",1)
    bullet(doc,"模型幻觉：所有 Wiki 结论保留来源，并由原始数据库周期核验。")
    bullet(doc,"敏感信息：提炼阶段明确禁止凭据入库，原始数据库不对 Agent 全量暴露。")
    bullet(doc,"知识膨胀：通过主题归纳、重复检测和安全合并控制文件规模。")
    bullet(doc,"误删除：合并前支持 dry-run，正式合并时先写新文件再删除旧文件。")
    bullet(doc,"成本失控：增量游标、文件哈希、批次处理和按需读取共同控制调用量。")

    doc.add_heading("八、预期价值与下一步",1)
    para(doc,"该机制把 Agent 从“一次性问答工具”升级为“具备可持续学习能力、且记忆可审计可治理的数字助手”。核心收益是减少重复沟通、提升回答一致性、沉淀组织知识，并在成本和风险可控的前提下支持多 Agent 共享长期记忆。")
    add_table(doc,["阶段","建议建设项"],[
        ["近期","接入统一调度；增加运行日志、失败重试和告警；明确敏感信息分类规则"],
        ["中期","增加用户/项目隔离、权限控制、记忆有效期和人工确认工作台"],
        ["长期","引入质量指标、语义检索、版本管理和跨 Agent 记忆治理平台"],
    ])
    para(doc,"建议采用“小范围试点—质量评估—权限治理—逐步推广”的路径，先验证记忆命中率、事实准确率、调用成本和用户体验，再扩大使用范围。",True)

    # 页脚
    for section in doc.sections:
        footer=section.footer.paragraphs[0]; footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
        footer.add_run("Agent 长期记忆机制建设方案").font.size=Pt(8)
    doc.save(OUT)


if __name__ == "__main__":
    create_doc(); print(OUT)
