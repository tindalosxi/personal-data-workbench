#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把中文写作规范解析成结构化 spec —— 规则驱动排版的第一步。

能识别的规则（认不出会列出来，不装懂）：
  页面：A4/16开、横向/纵向、页边距上下左右
  字体字号：黑体/仿宋/宋体/楷体/微软雅黑 + 初号…小五 或 16pt
  加粗 / 下划线 / 居中·左对齐·右对齐·两端对齐
  行距：固定值 28 磅 / 1.5 倍
  首行缩进 N 字符
  目录：需要/不需要，几级
  页码：页脚居中/右侧
  插图：`在…后插入图片 路径，宽 12 厘米，图注 图1 xx`
  内容：文档里 `## 正文内容` 之后按 Markdown 写，支持 # 标题、- 列表、![图注](路径)、**加粗**、__下划线__

用法：
  python scripts/spec_parse.py rules.md --json out.json     # 只解析
  python scripts/make_doc.py --rules rules.md --out a.docx  # 解析并生成
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FONT_WORDS = ["仿宋_GB2312", "仿宋", "宋体", "黑体", "楷体_GB2312", "楷体", "微软雅黑", "等线", "方正小标宋"]
SIZE_WORDS = ["初号", "小初", "一号", "小一", "二号", "小二", "三号", "小三",
              "四号", "小四", "五号", "小五"]
SIZE_PT = {"初号": 42, "小初": 36, "一号": 26, "小一": 24, "二号": 22, "小二": 18,
           "三号": 16, "小三": 15, "四号": 14, "小四": 12, "五号": 10.5, "小五": 9}


def _font_in(line: str) -> str | None:
    for f in FONT_WORDS:
        if f in line:
            return "仿宋_GB2312" if f == "仿宋" else ("楷体_GB2312" if f == "楷体" else f)
    return None


def _size_in(line: str) -> float | None:
    for s in SIZE_WORDS:
        if s in line:
            return SIZE_PT[s]
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|磅)", line, re.I)
    return float(m.group(1)) if m else None


def _style_from(line: str) -> dict:
    st: dict = {}
    f = _font_in(line)
    if f:
        st["font"] = f
    s = _size_in(line)
    if s:
        st["size"] = s
    if "加粗" in line or "粗体" in line:
        st["bold"] = True
    if "下划线" in line:
        st["underline"] = True
    if "居中" in line:
        st["align"] = "center"
    elif "两端对齐" in line:
        st["align"] = "justify"
    elif "右对齐" in line:
        st["align"] = "right"
    elif "左对齐" in line:
        st["align"] = "left"
    m = re.search(r"行距\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*磅", line)
    if m:
        st["line_spacing"] = float(m.group(1))
    elif re.search(r"行距\s*(?:为|：|:)?\s*(\d+(?:\.\d+)?)\s*倍", line):
        st["line_spacing"] = float(re.search(r"(\d+(?:\.\d+)?)\s*倍", line).group(1))
    m = re.search(r"首行缩进\s*(\d+)\s*字符?", line)
    if m:
        st["first_line_indent_chars"] = int(m.group(1))
    return st


def parse_rules(text: str) -> dict:
    spec: dict = {"page": {}, "styles": {}, "toc": {}, "footer": {}, "blocks": []}
    matched: list[str] = []
    unknown: list[str] = []
    images: list[dict] = []

    # ---------------- 页面
    if re.search(r"\bA4\b|A4\s*纸", text, re.I):
        spec["page"]["size"] = "A4"
        matched.append("纸张 A4")
    if "16开" in text or "16 开" in text:
        spec["page"]["size"] = "16K"
        matched.append("纸张 16 开")
    if "横向" in text:
        spec["page"]["orientation"] = "landscape"
        matched.append("横向")

    m = re.search(r"页边距[^\n]*", text)
    if m:
        line = m.group(0)
        nums = re.findall(r"(\d+(?:\.\d+)?)\s*(?:cm|厘米|㎝)?", line)
        # 允许"上3.7 下3.5 左2.8 右2.6"或"上下2.54 左右3.17"
        pairs = dict(re.findall(r"(上|下|左|右)\s*[：:为]?\s*(\d+(?:\.\d+)?)", line))
        if pairs:
            spec["page"]["margins_cm"] = {
                "top": float(pairs.get("上", 2.54)), "bottom": float(pairs.get("下", 2.54)),
                "left": float(pairs.get("左", 3.17)), "right": float(pairs.get("右", 3.17)),
            }
            matched.append(f"页边距 {spec['page']['margins_cm']}")
        elif len(nums) >= 4:
            spec["page"]["margins_cm"] = {"top": float(nums[0]), "bottom": float(nums[1]),
                                          "left": float(nums[2]), "right": float(nums[3])}
            matched.append(f"页边距 {spec['page']['margins_cm']}")

    # ---------------- 目录 / 页码
    if re.search(r"(需要|生成|加上|要有)\s*目录|目录(页)?[：:]\s*(需要|要有)", text):
        spec["toc"] = {"enabled": True}
        m = re.search(r"(\d)\s*级目录", text)
        if m:
            spec["toc"]["levels"] = int(m.group(1))
        matched.append("生成目录")
    elif re.search(r"不(需要|要)\s*目录", text):
        spec["toc"] = {"enabled": False}
        matched.append("不要目录")

    if re.search(r"页脚[^\n]*页码|页码[^\n]*页脚", text):
        spec["footer"] = {"page_number": True,
                          "align": "right" if "右" in text else "center"}
        matched.append("页脚页码")

    # ---------------- 标题 / 正文
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    for raw_line in lines:
        # 规则常写成列表项（"- 标题：..."），先把列表符号剥掉
        line = re.sub(r"^[-*+]\s+|^\d+[.)、]\s*", "", raw_line).strip()
        if re.match(r"^文档标题|^大标题|^题名|^标题", line) and ("：" in line or ":" in line):
            st = _style_from(line)
            if st:
                spec["styles"]["title"] = st
                matched.append(f"标题样式 {st}")
        elif re.match(r"^正文", line):
            st = _style_from(line)
            if st:
                spec["styles"]["body"] = st
                matched.append(f"正文样式 {st}")
        elif re.match(r"^(一级标题|1级标题|H1|标题一)", line):
            st = _style_from(line)
            if st:
                spec["styles"]["h1"] = st
                matched.append(f"一级标题样式 {st}")
        elif re.match(r"^(二级标题|2级标题|H2|标题二)", line):
            st = _style_from(line)
            if st:
                spec["styles"]["h2"] = st
                matched.append(f"二级标题样式 {st}")
        elif re.match(r"^(三级标题|3级标题|H3|标题三)", line):
            st = _style_from(line)
            if st:
                spec["styles"]["h3"] = st
                matched.append(f"三级标题样式 {st}")

    # ---------------- 插图（规则里直接指定）
    for m in re.finditer(r"在(.{0,80}?)(?:之后|后面|后|下面)?\s*(?:插入|添加|放)\s*(?:图片|插图)\s*[：:]?\s*"
                         r"([^\s，。、]+\.(?:png|jpg|jpeg|gif|bmp|webp))([^\n]*)", text):
        anchor, path, rest = m.group(1), m.group(2), m.group(3)
        width = re.search(r"宽\s*(\d+(?:\.\d+)?)\s*(?:cm|厘米)", rest)
        cap = re.search(r"图注\s*[：:]?\s*([^\n，。]{1,40})", rest)
        images.append({
            "anchor": anchor.strip().strip("“”\"'"),
            "block": {"type": "image", "path": path,
                      "width_cm": float(width.group(1)) if width else 12,
                      "caption": cap.group(1).strip() if cap else ""},
        })
        matched.append(f"插图 {path}")

    # ---------------- 正文内容
    content_text = ""
    # 「幻灯片 / 页面」也算内容标记：PPT 要用它后面的文字解析分页，只是不再拆成 Word 段落
    is_ppt = bool(re.search(r"幻灯片|PPT|pptx|演示文稿", text, re.I))
    m = re.search(r"^#{1,6}\s*[^\n]{0,12}?(?:正文内容|表格数据|幻灯片)[^\n]*$", text, re.M) or \
        re.search(r"^#{1,6}\s*内容\s*$", text, re.M) or \
        re.search(r"^(?:正文内容|内容)[：:]\s*$", text, re.M)
    if m:
        content_text = text[m.end():]

    blocks: list[dict] = []
    if content_text.strip() and not is_ppt:
        blocks = _parse_content(content_text)
        matched.append(f"正文内容 {len(blocks)} 段")

    # 兜底：用户直接把“规则 + 正文”混在一段话里时，没写「## 正文内容」也要能生成
    # PPT 的正文由幻灯片解析负责，别把页标题和要点再拆成 Word 段落
    if not blocks and not is_ppt:
        rule_head = re.compile(
            r"^(标题|正文|一级标题|二级标题|三级标题|字体|字号|页边距|行距|缩进|对齐|"
            r"目录|页码|封面|插图|目标格式|输出格式|表格数据)\s*[：:]")
        keep = []
        for ln in text.splitlines():
            s = ln.strip()
            if not s or s.startswith(("---", "```")):
                continue
            if rule_head.match(s):
                continue
            if s.startswith("|") and s.count("|") >= 2:
                continue
            keep.append(s)
        body = "\n".join(keep).strip()
        if body:
            blocks = _parse_content(body)
            matched.append(f"正文内容（自动识别）{len(blocks)} 段")

    # 图片按锚点插到对应段落之后；找不到锚点就放最后
    for item in images:
        block = item["block"]
        idx = None
        for i, b in enumerate(blocks):
            if b.get("type") == "paragraph" and item["anchor"] and \
                    item["anchor"] in (b.get("text") or ""):
                idx = i
                break
        if idx is None:
            blocks.append(block)
        else:
            blocks.insert(idx + 1, block)

    # ---------------- 目标格式：Excel / PPT
    if re.search(r"PPT|pptx|幻灯片|演示文稿", text, re.I):
        spec["format"] = "pptx"
        _parse_pptx_rules(text, spec, matched)
        spec.setdefault("pptx", {})
        m2 = re.search(r"^#{1,6}\s*(?:幻灯片|页面)\s*$", text, re.M)
        slides_text = text[m2.end():] if m2 else content_text
        spec["pptx"]["slides"] = _parse_slides(slides_text)
        if not spec["pptx"]["slides"]:
            unknown.append("没找到幻灯片内容：用 “# 封面：标题|副标题” 和 “## 页标题 + - 要点” 写")
        matched.append(f"幻灯片 {len(spec['pptx']['slides'])} 页")
    elif re.search(r"Excel|xlsx|工作表|列宽|冻结首行|自动筛选", text, re.I):
        spec["format"] = "xlsx"
        _parse_xlsx_rules(text, spec, matched)
        if not any(b.get("type") == "table" for b in blocks):
            unknown.append("Excel 没找到表格数据：正文内容里放一张 Markdown 表格")
    else:
        spec["format"] = "docx"

    spec["blocks"] = blocks
    spec.pop("_matched", None)

    return {"spec": spec, "report": {"matched": matched, "unknown": unknown,
                                     "images": len(images), "blocks": len(blocks)}}


def _parse_content(text: str) -> list[dict]:
    blocks: list[dict] = []
    lines = [l.rstrip() for l in text.splitlines()]
    has_title = any(l.strip().startswith("# ") for l in lines if l.strip())
    shifted: list[dict] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        if not raw.strip():
            continue
        s = raw.strip()

        # Markdown 表格：连续的 | 行
        if s.startswith("|"):
            rows = []
            while i <= len(lines):
                cur = lines[i - 1].strip() if i - 1 < len(lines) else ""
                if not cur.startswith("|"):
                    break
                cells = [c.strip() for c in cur.strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                shifted.append({"type": "table", "header": rows[0], "rows": rows[1:]})
            continue

        if s.startswith("# "):
            shifted.append({"type": "title", "text": s[2:].strip()})
        elif s.startswith("###"):
            shifted.append({"type": "heading", "level": 3, "text": s.lstrip("#").strip()})
        elif s.startswith("##"):
            shifted.append({"type": "heading", "level": 2, "text": s.lstrip("#").strip()})
        elif s.startswith("#"):
            shifted.append({"type": "heading", "level": 1, "text": s.lstrip("#").strip()})
        elif re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", s):
            m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", s)
            shifted.append({"type": "image", "path": m.group(2), "caption": m.group(1),
                            "width_cm": 12})
        elif re.match(r"^[-*+]\s+", s):
            item = re.sub(r"^[-*+]\s+", "", s)
            if shifted and shifted[-1].get("type") == "list" and not shifted[-1].get("ordered"):
                shifted[-1]["items"].append(item)
            else:
                shifted.append({"type": "list", "ordered": False, "items": [item]})
        elif re.match(r"^\d+[.)]\s+", s):
            item = re.sub(r"^\d+[.)]\s+", "", s)
            if shifted and shifted[-1].get("type") == "list" and shifted[-1].get("ordered"):
                shifted[-1]["items"].append(item)
            else:
                shifted.append({"type": "list", "ordered": True, "items": [item]})
        else:
            shifted.append({"type": "paragraph", "runs": _runs(s)})

    # 有文档标题时，正文里的 ## 就是"一级标题"（# 已被标题占用），整体上移一级
    if has_title:
        for b in shifted:
            if b["type"] == "heading":
                b["level"] = max(1, b["level"] - 1)
    return shifted


def _plain(s: str) -> str:
    return re.sub(r"\*\*|__", "", s)


def _runs(s: str) -> list[dict]:
    """**加粗** 与 __下划线__ → 富文本 run 列表。"""
    tokens = re.split(r"(\*\*[^*]+\*\*|__[^_]+__)", s)
    runs = []
    for t in tokens:
        if not t:
            continue
        if t.startswith("**") and t.endswith("**"):
            runs.append({"text": t[2:-2], "bold": True})
        elif t.startswith("__") and t.endswith("__"):
            runs.append({"text": t[2:-2], "underline": True})
        else:
            runs.append({"text": t})
    return runs


def load_rules_file(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".md", ".txt"):
        return path.read_text(encoding="utf-8", errors="replace")
    if ext == ".docx":
        from docx import Document
        doc = Document(str(path))
        parts = [p.text for p in doc.paragraphs]
        for t in doc.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(parts)
    raise ValueError(f"不支持的规则文件格式：{ext}")


def main(argv: list[str]) -> int:
    if len(argv) < 1:
        print(__doc__)
        return 2
    path = Path(argv[0])
    try:
        data = parse_rules(load_rules_file(path))
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"解析失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))

# ---------------------------------------------------------------- Excel / PPT 规则

def _parse_xlsx_rules(text: str, spec: dict, matched: list[str]) -> None:
    x: dict = {}
    m = re.search(r"工作表名[：:]\s*([^\s，。]{1,30})", text)
    if m:
        x["sheet"] = m.group(1)
        matched.append(f"工作表名 {x['sheet']}")
    if re.search(r"表头[^\n]{0,10}(加粗|黑体|粗体)", text):
        x.setdefault("header", {})["bold"] = True
        matched.append("表头加粗")
    if re.search(r"表头[^\n]{0,10}居中", text):
        x.setdefault("header", {})["align"] = "center"
        matched.append("表头居中")
    if re.search(r"冻结首行|冻结表头", text):
        x["freeze"] = "A2"
        matched.append("冻结首行")
    if re.search(r"自动筛选|启用筛选", text):
        x["autofilter"] = True
        matched.append("自动筛选")
    m = re.search(r"列宽[：:]?\s*([A-Z]\s*=?\s*\d+(?:\.\d+)?(?:\s*[,，]\s*[A-Z]\s*=?\s*\d+(?:\.\d+)?)*)", text)
    if m:
        widths = {}
        for part in re.split(r"[,，]", m.group(1)):
            mm = re.match(r"\s*([A-Z])\s*=?\s*(\d+(?:\.\d+)?)", part)
            if mm:
                widths[mm.group(1)] = float(mm.group(2))
        if widths:
            x["widths"] = widths
            matched.append(f"列宽 {widths}")
    if re.search(r"金额[^\n]{0,20}(两位小数|2\s*位小数|右对齐)", text):
        x.setdefault("number_formats", {})["金额"] = "#,##0.00"
        x.setdefault("align", {})["金额"] = "right"
        matched.append("金额列 两位小数 + 右对齐")
    if re.search(r"日期[^\n]{0,20}(YYYY-MM-DD|yyyy-mm-dd|年-月-日)", text):
        x.setdefault("number_formats", {})["日期"] = "yyyy-mm-dd"
        matched.append("日期列 yyyy-mm-dd")
    if re.search(r"横向|A4\s*横向", text):
        x["page"] = {"orientation": "landscape"}
        matched.append("打印横向")
    if x:
        spec["xlsx"] = x


def _parse_pptx_rules(text: str, spec: dict, matched: list[str]) -> None:
    p: dict = {}
    if re.search(r"16\s*[:：]\s*9", text):
        p["size"] = "16:9"
        matched.append("画幅 16:9")
    elif re.search(r"4\s*[:：]\s*3", text):
        p["size"] = "4:3"
        matched.append("画幅 4:3")
    m = re.search(r"标题字号\s*[：:]?\s*(\d+)", text)
    if m:
        p["title_size"] = float(m.group(1))
        matched.append(f"标题字号 {m.group(1)}")
    m = re.search(r"正文字号\s*[：:]?\s*(\d+)", text)
    if m:
        p["body_size"] = float(m.group(1))
        matched.append(f"正文字号 {m.group(1)}")
    if re.search(r"页码", text) and re.search(r"不要|不需要|去掉", text) is None:
        p["page_number"] = True
        matched.append("显示页码")
    elif re.search(r"不(要|需要)页码", text):
        p["page_number"] = False
        matched.append("不显示页码")
    if p:
        spec["pptx"] = p


def _parse_slides(text: str) -> list[dict]:
    slides: list[dict] = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        m = re.match(r"^#\s*封面[：:]\s*(.+)$", s)
        if m:
            parts = [x.strip() for x in re.split(r"[|｜]", m.group(1))]
            slides.append({"type": "cover", "title": parts[0],
                           "subtitle": parts[1] if len(parts) > 1 else ""})
            continue
        m = re.match(r"^#{2,3}\s*(.+)$", s)
        if m:
            slides.append({"type": "bullets", "title": m.group(1).strip(), "items": []})
            continue
        m = re.match(r"^[-*+]\s+(.+)$", s)
        if m and slides:
            slides[-1].setdefault("items", []).append(m.group(1).strip())
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)", s)
        if m:
            slides.append({"type": "image", "title": m.group(1) or "图示",
                           "path": m.group(2), "caption": m.group(1)})
    return slides
