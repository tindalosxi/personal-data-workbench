#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则驱动的文档生成器 —— 把"格式规范"直接渲染成 docx。

和"模板套版"的区别：
  模板套版 = 有一份现成的文件，只换里面的字（保真度最高，但形状被原件锁死）
  本生成器 = 没有原件，按规则从零排（字体/字号/行距/缩进/对齐/下划线/加粗/目录/页码/图片/表格）

规范（spec）是纯 JSON，字段见 docs/格式规范-schema.md。
所有长度单位：字号 pt，页边距 cm，行距 pt（或 "1.5" 表示 1.5 倍）。

用法：
  python scripts/make_doc.py --json spec.json --out out.docx
  python scripts/make_doc.py --rules 写作规范.md --out out.docx   # 先解析再生成
  python scripts/make_doc.py --rules 写作规范.md --dry-run        # 只打印解析结果
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_ALIASES = {
    "宋体": "宋体", "仿宋": "仿宋_GB2312", "仿宋体": "仿宋_GB2312", "仿宋_gb2312": "仿宋_GB2312",
    "黑体": "黑体", "楷体": "楷体_GB2312", "楷体_gb2312": "楷体_GB2312",
    "微软雅黑": "微软雅黑", "等线": "等线", "方正小标宋": "方正小标宋简体",
}
SIZE_NAMES = {
    "初号": 42, "小初": 36, "一号": 26, "小一": 24, "二号": 22, "小二": 18,
    "三号": 16, "小三": 15, "四号": 14, "小四": 12, "五号": 10.5, "小五": 9,
}
ALIGN = {"center": "center", "居中": "center", "left": "left", "左对齐": "left",
         "right": "right", "右对齐": "right", "justify": "justify", "两端对齐": "justify"}

DEFAULT_SPEC = {
    "page": {"size": "A4", "orientation": "portrait",
             "margins_cm": {"top": 2.54, "bottom": 2.54, "left": 3.17, "right": 3.17}},
    "styles": {
        "title": {"font": "黑体", "size": 22, "bold": True, "align": "center", "space_after": 18},
        "h1": {"font": "黑体", "size": 16, "bold": True, "space_before": 12, "space_after": 6},
        "h2": {"font": "黑体", "size": 14, "bold": True, "space_before": 10, "space_after": 4},
        "h3": {"font": "黑体", "size": 12, "bold": True, "space_before": 8, "space_after": 3},
        "body": {"font": "仿宋_GB2312", "size": 16, "first_line_indent_chars": 2,
                 "line_spacing": 28, "align": "justify"},
        "caption": {"font": "楷体_GB2312", "size": 10.5, "align": "center"},
    },
    "toc": {"enabled": True, "title": "目　录", "levels": 3},
    "footer": {"page_number": True, "align": "center"},
    "header": {"text": ""},
    "blocks": [],
}


def _merge(base: dict, patch: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def normalize_spec(spec: dict) -> dict:
    """补默认值 + 把字体别名、字号名、对齐别名规范成实际值。"""
    s = _merge(DEFAULT_SPEC, spec or {})
    for st in s.get("styles", {}).values():
        if isinstance(st, dict):
            f = st.get("font")
            if isinstance(f, str):
                st["font"] = FONT_ALIASES.get(f.strip().lower(), FONT_ALIASES.get(f.strip(), f))
            sz = st.get("size")
            if isinstance(sz, str):
                st["size"] = SIZE_NAMES.get(sz, _parse_pt(sz) or 12)
            al = st.get("align")
            if isinstance(al, str):
                st["align"] = ALIGN.get(al.strip(), al)
    for b in s.get("blocks", []):
        t = b.get("type")
        if t == "heading":
            al = b.get("align")
            if isinstance(al, str):
                b["align"] = ALIGN.get(al.strip(), al)
    return s


def _parse_pt(v) -> float | None:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(pt|磅)?\s*$", str(v))
    return float(m.group(1)) if m else None


# ---------------------------------------------------------------- 渲染

def _set_run_font(run, font: str | None, size: float | None,
                  bold=None, italic=None, underline=None, color: str | None = None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    if font:
        run.font.name = font
        rpr = run._element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            from docx.oxml import OxmlElement
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        rfonts.set(qn("w:eastAsia"), font)
        rfonts.set(qn("w:ascii"), "Times New Roman")
        rfonts.set(qn("w:hAnsi"), "Times New Roman")
    if size:
        run.font.size = Pt(float(size))
    if bold is not None:
        run.bold = bool(bold)
    if italic is not None:
        run.italic = bool(italic)
    if underline is not None:
        run.underline = bool(underline)
    if color:
        run.font.color.rgb = RGBColor.from_string(color.replace("#", "").upper())


def _apply_para_format(p, st: dict) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Cm, Pt

    align = st.get("align")
    if align:
        p.alignment = {"center": WD_ALIGN_PARAGRAPH.CENTER,
                       "left": WD_ALIGN_PARAGRAPH.LEFT,
                       "right": WD_ALIGN_PARAGRAPH.RIGHT,
                       "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
    pf = p.paragraph_format
    if st.get("space_before") is not None:
        pf.space_before = Pt(float(st["space_before"]))
    if st.get("space_after") is not None:
        pf.space_after = Pt(float(st["space_after"]))
    if st.get("first_line_indent_chars"):
        pf.first_line_indent = Cm(0.74 * float(st["first_line_indent_chars"]))
    ls = st.get("line_spacing")
    if ls:
        if isinstance(ls, str) and ls.endswith("倍"):
            pf.line_spacing = float(ls.rstrip("倍"))
        elif isinstance(ls, (int, float)) and float(ls) < 4:
            pf.line_spacing = float(ls)
        else:
            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            pf.line_spacing = Pt(float(str(ls).replace("磅", "")))


def _add_field(paragraph, instr: str, placeholder: str = "") -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = f" {instr} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    text_el = OxmlElement("w:t")
    text_el.text = placeholder
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    for el in (fld_begin, instr_el, fld_sep, text_el, fld_end):
        run._r.append(el)


def _style_paragraph(p, name: str, spec_styles: dict):
    """用样式名（Heading 1..3 / Normal）承载格式，目录才能抓到标题。"""
    try:
        p.style = name
    except Exception:
        pass


def _add_static_toc(doc, spec: dict, entries: list[dict]) -> None:
    """带页码的静态目录（页码按真实布局测出来，任何阅读器都能看到）。"""
    from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
    from docx.shared import Cm

    st = spec['styles'].get('title', {})
    body = spec['styles'].get('body', {})
    p = doc.add_paragraph()
    _style_paragraph(p, 'Heading 1', spec['styles'])
    r = p.add_run(spec['toc'].get('title') or '目　录')
    _set_run_font(r, st.get('font'), st.get('size'), bold=True, color='000000')
    p.alignment = 1

    sec = doc.sections[0]
    usable = sec.page_width.cm - sec.left_margin.cm - sec.right_margin.cm
    for e in entries:
        ep = doc.add_paragraph()
        ep.paragraph_format.tab_stops.add_tab_stop(
            Cm(usable), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        ep.paragraph_format.space_before = 0
        ep.paragraph_format.space_after = 0
        ep.paragraph_format.first_line_indent = Cm(0)
        r1 = ep.add_run(str(e.get('text', '')))
        _set_run_font(r1, body.get('font'), body.get('size'))
        r2 = ep.add_run('\t' + str(e.get('page', '')))
        _set_run_font(r2, body.get('font'), body.get('size'))


def _add_toc(doc, spec: dict) -> None:
    st = spec["styles"].get("title", {})
    p = doc.add_paragraph()
    _style_paragraph(p, "Heading 1", spec["styles"])
    r = p.add_run(spec["toc"].get("title") or "目　录")
    _set_run_font(r, st.get("font"), st.get("size"), bold=True, color="000000")
    p.alignment = 1  # center
    tp = doc.add_paragraph()
    _add_field(tp, f'TOC \\o "1-{int(spec["toc"].get("levels", 3))}" \\h \\z \\u')
    # 让 Word 打开文档时自动更新目录域
    try:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        settings = doc.settings.element
        if settings.find(qn("w:updateFields")) is None:
            el = OxmlElement("w:updateFields")
            el.set(qn("w:val"), "true")
            settings.append(el)
    except Exception:
        pass


def _add_page_number(doc, spec: dict) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    sec = doc.sections[0]
    footer = sec.footer
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = {"center": WD_ALIGN_PARAGRAPH.CENTER,
                   "right": WD_ALIGN_PARAGRAPH.RIGHT}.get(spec["footer"].get("align", "center"),
                                                          WD_ALIGN_PARAGRAPH.CENTER)
    _add_field(p, "PAGE", "1")


def _inline_runs(s: str) -> list[dict]:
    """把 **加粗** / __下划线__ 解析成 run 列表（列表项和段落共用）。"""
    runs = []
    for t in re.split(r"(\*\*[^*]+\*\*|__[^_]+__)", s):
        if not t:
            continue
        if t.startswith("**") and t.endswith("**") and len(t) > 4:
            runs.append({"text": t[2:-2], "bold": True})
        elif t.startswith("__") and t.endswith("__") and len(t) > 4:
            runs.append({"text": t[2:-2], "underline": True})
        else:
            runs.append({"text": t})
    return runs


def _render_block(doc, b: dict, styles: dict) -> None:
    """渲染单个正文块（标题/段落/列表/表格/图片/分页）。"""
    from docx.shared import Cm

    t = b.get('type')
    if t == 'title':
        p = doc.add_paragraph()
        st = dict(styles['title'], **(b.get('style') or {}))
        r = p.add_run(b.get('text', ''))
        _set_run_font(r, st.get('font'), st.get('size'), st.get('bold'),
                      st.get('italic'), st.get('underline'), color='000000')
        _apply_para_format(p, st)
        return

    if t == 'heading':
        level = min(int(b.get('level', 1)), 3)
        p = doc.add_paragraph()
        _style_paragraph(p, f'Heading {level}', styles)
        st = dict(styles.get(f'h{level}', styles['body']), **(b.get('style') or {}))
        r = p.add_run(b.get('text', ''))
        _set_run_font(r, st.get('font'), st.get('size'), st.get('bold', True),
                      color='000000')
        _apply_para_format(p, st)
        return

    if t == 'paragraph':
        p = doc.add_paragraph()
        st = dict(styles['body'], **(b.get('style') or {}))
        runs = b.get('runs')
        if runs:
            for rd in runs:
                r = p.add_run(rd.get('text', ''))
                _set_run_font(r, st.get('font'), st.get('size'),
                              rd.get('bold', st.get('bold')),
                              rd.get('italic'), rd.get('underline'))
        else:
            r = p.add_run(str(b.get('text', '')))
            _set_run_font(r, st.get('font'), st.get('size'), st.get('bold'))
        _apply_para_format(p, st)
        return

    if t == 'list':
        st = dict(styles['body'], **(b.get('style') or {}))
        st2 = dict(st)
        st2.pop('first_line_indent_chars', None)
        st2['align'] = 'left'
        for i, item in enumerate(b.get('items', []), 1):
            p = doc.add_paragraph()
            pr = p.add_run(f'{i}. ' if b.get('ordered', True) else '• ')
            _set_run_font(pr, st.get('font'), st.get('size'))
            for rd in _inline_runs(str(item)):
                r = p.add_run(rd['text'])
                _set_run_font(r, st.get('font'), st.get('size'),
                              rd.get('bold'), rd.get('italic'), rd.get('underline'))
            _apply_para_format(p, st2)
        return

    if t == 'table':
        rows = b.get('rows') or []
        header = b.get('header') or []
        cols = max([len(header)] + [len(r) for r in rows]) if (header or rows) else 0
        if not cols:
            return
        table = doc.add_table(rows=(1 if header else 0) + len(rows), cols=cols)
        table.style = b.get('style', 'Table Grid')
        if header:
            for j, h in enumerate(header):
                cell = table.rows[0].cells[j]
                cell.text = ''
                r = cell.paragraphs[0].add_run(str(h))
                _set_run_font(r, styles['body'].get('font'), 10.5, bold=True)
        for i, row in enumerate(rows):
            for j in range(cols):
                cell = table.rows[(1 if header else 0) + i].cells[j]
                cell.text = ''
                r = cell.paragraphs[0].add_run(str(row[j]) if j < len(row) else '')
                _set_run_font(r, styles['body'].get('font'), 10.5)
        return

    if t == 'image':
        path = Path(b.get('path', ''))
        if not path.is_absolute():
            path = (ROOT / path).resolve()
        if not path.is_file():
            doc.add_paragraph('[缺图片：' + str(b.get('path')) + ']')
            return
        p = doc.add_paragraph()
        p.alignment = 1
        p.add_run().add_picture(str(path), width=Cm(float(b.get('width_cm', 12))))
        if b.get('caption'):
            cp = doc.add_paragraph()
            st = styles['caption']
            r = cp.add_run(str(b['caption']))
            _set_run_font(r, st.get('font'), st.get('size'))
            _apply_para_format(cp, st)
        return

    if t == 'pagebreak':
        doc.add_page_break()
        return

    if t == 'toc':
        _add_toc(doc, {'styles': styles, 'toc': {'title': '目　录', 'levels': 3}})


def build_docx(spec: dict, out: Path | None = None) -> Path:
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Cm

    spec = normalize_spec(spec)
    doc = Document()

    # 页面
    sec = doc.sections[0]
    page = spec.get("page", {})
    size = str(page.get("size", "A4")).upper()
    width, height = (Cm(21.0), Cm(29.7)) if size == "A4" else (Cm(18.4), Cm(26.0))
    if str(page.get("orientation", "portrait")).lower() in ("landscape", "横向"):
        sec.orientation = WD_ORIENT.LANDSCAPE
        width, height = height, width
    sec.page_width, sec.page_height = width, height
    m = page.get("margins_cm") or {}
    sec.top_margin = Cm(float(m.get("top", 2.54)))
    sec.bottom_margin = Cm(float(m.get("bottom", 2.54)))
    sec.left_margin = Cm(float(m.get("left", 3.17)))
    sec.right_margin = Cm(float(m.get("right", 3.17)))

    styles = spec.get("styles", {})

    # 头部
    header_text = (spec.get("header") or {}).get("text")
    if header_text:
        hp = doc.sections[0].header.paragraphs[0]
        hp.text = header_text
        _set_run_font(hp.runs[0], styles["body"].get("font"), 9)

    # 目录：放在标题之后、正文之前
    blocks = list(spec.get('blocks', []))
    if (spec.get('toc') or {}).get('enabled'):
        lead = []
        while blocks and blocks[0].get('type') == 'title':
            lead.append(blocks.pop(0))
        for b in lead:
            _render_block(doc, b, styles)
        entries = (spec.get('toc') or {}).get('entries')
        if entries:
            _add_static_toc(doc, spec, entries)
        else:
            _add_toc(doc, spec)

    for b in blocks:
        _render_block(doc, b, styles)

    if (spec.get('footer') or {}).get('page_number'):
        _add_page_number(doc, spec)

    if out is None:
        out = ROOT / "data" / "outputs" / f"{datetime.now():%Y}/{datetime.now():%m}" / \
              f"规则生成_{datetime.now():%Y%m%d_%H%M%S}.docx"
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


# ============================================================ Excel
def build_xlsx(spec: dict, out: Path | None = None) -> Path:
    """按 spec 生成 xlsx：表头样式、冻结、列宽、数字格式、筛选、打印设置。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    spec = normalize_spec(spec)
    x = spec.get("xlsx") or {}
    body = spec.get("styles", {}).get("body", {})
    font_name = x.get("font") or body.get("font") or "宋体"

    wb = Workbook()
    ws = wb.active
    ws.title = str(x.get("sheet") or "Sheet1")

    table = next((b for b in spec.get("blocks", []) if b.get("type") == "table"), None)
    if table is None:
        raise ValueError("Excel 需要一张表格数据（Markdown 表格或 blocks 里的 table）")
    header = [str(h) for h in (table.get("header") or [])]
    rows = table.get("rows") or []
    cols = max([len(header)] + [len(r) for r in rows])

    start_row = 1
    title = x.get("title") or {}
    if title.get("text"):
        ws.cell(row=1, column=1, value=str(title["text"]))
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(cols, 1))
        c = ws.cell(row=1, column=1)
        c.font = Font(name=font_name, size=float(title.get("size", 16)), bold=True)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = float(title.get("height", 28))
        start_row = 2

    thin = Side(style="thin", color="B7C0CC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_style = x.get("header") or {}
    fill_color = str(header_style.get("fill") or "E8EEF7")

    for j, h in enumerate(header, 1):
        cell = ws.cell(row=start_row, column=j, value=h)
        cell.font = Font(name=font_name, size=float(header_style.get("size", 11)),
                         bold=bool(header_style.get("bold", True)))
        if fill_color:
            cell.fill = PatternFill("solid", fgColor=fill_color)
        cell.alignment = Alignment(horizontal=str(header_style.get("align", "center")),
                                   vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[start_row].height = float(header_style.get("height", 22))

    formats = {str(k): str(v) for k, v in (x.get("number_formats") or {}).items()}
    aligns = {str(k): str(v) for k, v in (x.get("align") or {}).items()}
    for i, row in enumerate(rows, 1):
        for j in range(1, cols + 1):
            value = row[j - 1] if j - 1 < len(row) else ""
            cell = ws.cell(row=start_row + i, column=j, value=value)
            cell.font = Font(name=font_name, size=float(body.get("size") or 11))
            name = header[j - 1] if j - 1 < len(header) else ""
            cell.alignment = Alignment(horizontal=aligns.get(name, "left"),
                                       vertical="center", wrap_text=False)
            if name in formats:
                cell.number_format = formats[name]
            cell.border = border

    for j in range(1, cols + 1):
        name = header[j - 1] if j - 1 < len(header) else ""
        width = (x.get("widths") or {}).get(name) or (x.get("widths") or {}).get(get_column_letter(j))
        if not width:
            longest = max([len(str(header[j - 1])) if j - 1 < len(header) else 0] +
                          [len(str(r[j - 1])) for r in rows if j - 1 < len(r)] + [8])
            width = min(max(longest * 2 + 2, 10), 40)
        # 有数字格式的列（日期/金额）给足宽度，避免渲染时被截断
        name_fmt = formats.get(name)
        if name_fmt and name_fmt.lower().startswith("yyyy"):
            width = max(float(width), 16)
        elif name_fmt:
            width = max(float(width), 12)
        ws.column_dimensions[get_column_letter(j)].width = float(width)

    freeze = x.get("freeze")
    if freeze is True:
        freeze = f"A{start_row + 1}"
    if freeze:
        ws.freeze_panes = str(freeze)
    if x.get("autofilter"):
        ws.auto_filter.ref = (f"A{start_row}:{get_column_letter(cols)}{start_row + len(rows)}")

    page = x.get("page") or {}
    if page:
        ws.page_setup.orientation = "landscape" if str(page.get("orientation", "")).startswith("land") else "portrait"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    if out is None:
        out = ROOT / "data" / "outputs" / f"{datetime.now():%Y}" / f"{datetime.now():%m}" / \
              f"规则生成_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out


# ============================================================ PPT
def build_pptx(spec: dict, out: Path | None = None) -> Path:
    """按 spec 生成 pptx：封面、要点页、图片页、页码。"""
    from pptx import Presentation
    from pptx.util import Inches, Pt

    spec = normalize_spec(spec)
    p = spec.get("pptx") or {}
    styles = spec.get("styles", {})
    font_name = p.get("font") or styles.get("body", {}).get("font") or "微软雅黑"
    ratio = str(p.get("size") or "16:9")
    prs = Presentation()
    if ratio.replace(" ", "") in ("16:9", "169"):
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    else:
        prs.slide_width, prs.slide_height = Inches(10), Inches(7.5)

    title_size = float(p.get("title_size") or 32)
    body_size = float(p.get("body_size") or 20)

    def add_text(slide, text, left, top, width, height, size, bold=False, align=0):
        from pptx.enum.text import PP_ALIGN
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap = True
        para = tf.paragraphs[0]
        para.text = text
        para.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                          "right": PP_ALIGN.RIGHT}.get(align, PP_ALIGN.LEFT)
        for run in para.runs:
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.name = font_name
        return box

    slides = p.get("slides") or []
    if not slides:
        raise ValueError("PPT 需要幻灯片内容（spec.pptx.slides 或 ## 幻灯片 段）")

    w, h = prs.slide_width, prs.slide_height
    for idx, s in enumerate(slides, 1):
        kind = s.get("type") or "bullets"
        layout = prs.slide_layouts[6]  # 空白版式，全部自己摆
        slide = prs.slides.add_slide(layout)

        if kind == "cover":
            add_text(slide, str(s.get("title", "")), Inches(0.9), Inches(2.4),
                     w - Inches(1.8), Inches(1.4), title_size + 8, bold=True, align="center")
            if s.get("subtitle"):
                add_text(slide, str(s["subtitle"]), Inches(0.9), Inches(3.9),
                         w - Inches(1.8), Inches(0.9), body_size, align="center")
            continue

        add_text(slide, str(s.get("title", "")), Inches(0.8), Inches(0.5),
                 w - Inches(1.6), Inches(1.0), title_size, bold=True)
        top = Inches(1.6)
        if kind == "image" and s.get("path"):
            img = Path(str(s["path"]))
            if not img.is_absolute():
                img = (ROOT / img).resolve()
            if img.is_file():
                from PIL import Image as _Image
                iw, ih = _Image.open(img).size
                max_w = w - Inches(1.6)
                width = min(max_w, Inches(9))
                height = int(width * ih / iw)
                slide.shapes.add_picture(str(img), Inches(0.8), top, width=width, height=height)
            if s.get("caption"):
                add_text(slide, str(s["caption"]), Inches(0.8), h - Inches(1.2),
                         w - Inches(1.6), Inches(0.5), body_size - 4, align="center")
        else:
            items = s.get("items") or []
            if items:
                box = slide.shapes.add_textbox(Inches(0.9), top, w - Inches(1.8), h - Inches(2.6))
                tf = box.text_frame
                tf.word_wrap = True
                for i, item in enumerate(items):
                    para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    para.text = "• " + str(item)
                    para.space_after = Pt(10)
                    for run in para.runs:
                        run.font.size = Pt(body_size)
                        run.font.name = font_name

        if p.get("page_number", True) and kind != "cover":
            add_text(slide, str(idx), w - Inches(1.1), h - Inches(0.7),
                     Inches(0.6), Inches(0.4), 12, align="right")

    if out is None:
        out = ROOT / "data" / "outputs" / f"{datetime.now():%Y}" / f"{datetime.now():%m}" / \
              f"规则生成_{datetime.now():%Y%m%d_%H%M%S}.pptx"
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return out


def build(spec: dict, out: Path | None = None) -> Path:
    """按输出扩展名分派：docx / xlsx / pptx。"""
    suffix = Path(out).suffix.lower() if out else ".docx"
    if suffix == ".xlsx":
        return build_xlsx(spec, out)
    if suffix == ".pptx":
        return build_pptx(spec, out)
    return build_docx(spec, out)
