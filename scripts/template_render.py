#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用模板渲染器（编译向导生成模板目录时复制过去，可独立运行）。

只做一件事：把 template.* 里的 {{槽位}} 换成值，其余一律不动。
支持 docx / xlsx / pptx；不重建文档、不碰样式。

用法：
    python render.py --set 姓名=王五 --set 日期=2026-12-08
    python render.py --json fields.json --out out.docx
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import unicodedata
import zipfile
from copy import copy, deepcopy
from datetime import date, datetime
from pathlib import Path

from lxml import etree

HERE = Path(__file__).resolve().parent
FIELDS = HERE / "fields.json"


def _template_file() -> Path:
    for p in sorted(HERE.glob("template.*")):
        if p.suffix.lower() in {".docx", ".xlsx", ".pptx", ".txt", ".md"}:
            return p
    raise FileNotFoundError("模板目录里没有 template.*（先跑编译向导）")


def _meta() -> dict:
    try:
        return json.loads(FIELDS.read_text(encoding="utf-8"))
    except Exception:
        return {"template": HERE.name, "fields": []}


def replace_text_runs(runs, mapping) -> int:
    """按原文匹配，保留命中范围之外的文字及其样式。"""
    original = "".join(run.text or "" for run in runs)
    if not original or not mapping:
        return 0
    pattern = re.compile("|".join(re.escape(text) for text in sorted(mapping, key=len, reverse=True)))
    matches = list(pattern.finditer(original))
    bounds = []
    offset = 0
    for run in runs:
        end = offset + len(run.text or "")
        if offset != end:
            bounds.append((offset, end, run))
        offset = end

    for match in reversed(matches):
        replacement = mapping[match.group()]
        for start, end, run in bounds:
            if end <= match.start():
                continue
            if start >= match.end():
                break
            left = max(0, match.start() - start)
            right = min(end - start, match.end() - start)
            text = run.text or ""
            run.text = text[:left] + replacement + text[right:]
            if run.text != run.text.strip() and isinstance(run, etree._Element):
                run.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            replacement = ""
    return len(matches)


WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
TEXT_PARTS = {
    ".docx": (re.compile(r"word/(?:document|header\d+|footer\d+|footnotes|endnotes)\.xml"),
              WORD + "p", WORD + "t"),
    ".pptx": (re.compile(r"ppt/slides/slide\d+\.xml"), DRAWING + "p", DRAWING + "t"),
}
SUPPORTED = {".docx", ".xlsx", ".pptx"}


def _xml(data):
    return etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True))


def _xml_bytes(root):
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def _paragraph_nodes(paragraph, paragraph_tag, text_tag):
    # 嵌套文本框有自己的段落，不要跨文本框拼接。
    for node in paragraph.iter(text_tag):
        nearest = next(node.iterancestors(paragraph_tag), None)
        if nearest is paragraph:
            yield node


def _string_nodes(element):
    return element.findall(SHEET + "t") + element.findall(SHEET + "r/" + SHEET + "t")


def _column_index(letters):
    index = 0
    for char in letters:
        index = index * 26 + ord(char) - ord("A") + 1
    return index


def _cell_width(sheet, address):
    letters = re.match(r"[A-Z]+", address)
    if not letters:
        return None
    first = last = _column_index(letters.group())
    for region in sheet.findall(SHEET + "mergeCells/" + SHEET + "mergeCell"):
        start, _, end = region.get("ref", "").partition(":")
        if start == address and end:
            end_column = re.match(r"[A-Z]+", end)
            if end_column:
                last = _column_index(end_column.group())
            break
    columns = sheet.findall(SHEET + "cols/" + SHEET + "col")
    defaults = sheet.find(SHEET + "sheetFormatPr")
    default_width = float(defaults.get("defaultColWidth", "8.43")) if defaults is not None else 8.43
    return sum(next((0 if col.get("hidden") in ("1", "true") else float(col.get("width", default_width))
                     for col in columns if int(col.get("min")) <= index <= int(col.get("max"))),
                    default_width) for index in range(first, last + 1))


def _text_columns(text):
    return max((sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in line)
                for line in text.splitlines()), default=0)


def _fit_cell(sheet, cell, text, styles, style_cache, part):
    address = cell.get("r", "")
    width = _cell_width(sheet, address)
    columns = _text_columns(text)
    if width is None or not columns or columns <= max(1, width - 1):
        return False
    xf_list = styles.find(SHEET + "cellXfs") if styles is not None else None
    style_id = int(cell.get("s", "0"))
    xf = xf_list[style_id] if xf_list is not None and style_id < len(xf_list) else None
    alignment = xf.find(SHEET + "alignment") if xf is not None else None
    label = f"{part.rsplit('/', 1)[-1]} {address}"
    if (not width or columns > (width - 1) * 2 or "\n" in text or xf is None
            or (alignment is not None and (alignment.get("wrapText") in ("1", "true")
                or int(alignment.get("textRotation", "0")) or int(alignment.get("indent", "0"))))):
        print(f"版式复核：{label} 的文字较长，请检查原表或打印预览。")
        return False
    if alignment is not None and alignment.get("shrinkToFit") in ("1", "true"):
        return False
    if style_id not in style_cache:
        fitted = deepcopy(xf)
        fitted.set("applyAlignment", "1")
        new_alignment = fitted.find(SHEET + "alignment")
        if new_alignment is None:
            # alignment 在 protection 及 extLst 之前。
            new_alignment = etree.Element(SHEET + "alignment")
            fitted.insert(0, new_alignment)
        new_alignment.set("shrinkToFit", "1")
        style_cache[style_id] = len(xf_list)
        xf_list.append(fitted)
        xf_list.set("count", str(len(xf_list)))
    cell.set("s", str(style_cache[style_id]))
    return True


def _rewrite_sheets(archive, mapping, fit):
    changed = {}
    hits = 0
    shared_part = "xl/sharedStrings.xml"
    style_part = "xl/styles.xml"
    names = set(archive.namelist())
    shared_text = {}
    if shared_part in names:
        shared = _xml(archive.read(shared_part))
        for index, string in enumerate(shared.findall(SHEET + "si")):
            nodes = _string_nodes(string)
            count = replace_text_runs(nodes, mapping)
            if count:
                hits += count
                shared_text[index] = "".join(node.text or "" for node in nodes)
        if shared_text:
            changed[shared_part] = _xml_bytes(shared)
    styles = _xml(archive.read(style_part)) if fit and style_part in names else None
    style_cache = {}
    for part in sorted(names):
        if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", part):
            continue
        sheet = _xml(archive.read(part))
        edited = False
        for cell in sheet.iter(SHEET + "c"):
            if cell.find(SHEET + "f") is not None:
                continue
            text = None
            if cell.get("t") == "inlineStr":
                container = cell.find(SHEET + "is")
                if container is None:
                    continue
                nodes = _string_nodes(container)
                count = replace_text_runs(nodes, mapping)
                if count:
                    hits += count
                    edited = True
                    text = "".join(node.text or "" for node in nodes)
            elif fit and cell.get("t") == "s":
                index = cell.findtext(SHEET + "v")
                text = shared_text.get(int(index)) if index and index.isdigit() else None
            if fit and text is not None:
                edited |= _fit_cell(sheet, cell, text, styles, style_cache, part)
        if edited:
            changed[part] = _xml_bytes(sheet)
    if style_cache:
        changed[style_part] = _xml_bytes(styles)
    return changed, hits


def rewrite_office(template: Path, out: Path, mapping, *, fit: bool = False) -> int:
    """只修改包含槽位的 OOXML 部件，其他部件按原字节复制。"""
    with tempfile.TemporaryDirectory(prefix=".office-", dir=out.parent) as folder:
        draft = Path(folder) / out.name
        with zipfile.ZipFile(template) as archive:
            if template.suffix.lower() == ".xlsx":
                changed, hits = _rewrite_sheets(archive, mapping, fit)
            else:
                part_pattern, paragraph_tag, text_tag = TEXT_PARTS[template.suffix.lower()]
                changed, hits = {}, 0
                for part in archive.namelist():
                    if part_pattern.fullmatch(part):
                        root = _xml(archive.read(part))
                        count = sum(replace_text_runs(list(_paragraph_nodes(p, paragraph_tag, text_tag)), mapping)
                                    for p in root.iter(paragraph_tag))
                        if count:
                            hits += count
                            changed[part] = _xml_bytes(root)
            if not hits:
                return 0
            with zipfile.ZipFile(draft, "w") as generated:
                for info in archive.infolist():
                    generated.writestr(copy(info), changed[info.filename] if info.filename in changed
                                       else archive.read(info))
        draft.replace(out)
    return hits


def default_out(values: dict) -> Path:
    meta = _meta()
    name = meta.get("template") or HERE.name
    today = datetime.now()
    base = HERE.parent.parent / "outputs" / str(today.year) / f"{today.month:02d}"
    purpose = str(values.get("用途") or values.get("事由") or "").strip()
    safe = re.sub(r"[\\/:*?\"<>|]", "", purpose)[:10]
    stem = f"{name}_{safe}_{today:%Y%m%d}" if safe else f"{name}_{today:%Y%m%d}"
    return base / f"{stem}{_template_file().suffix}"


def _uniquify(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        cand = p.with_name(f"{p.stem}_{i}{p.suffix}")
        if not cand.exists():
            return cand
        i += 1


def build(values: dict, out: Path | None = None) -> Path:
    meta = _meta()
    fields = meta.get("fields", [])
    missing = [f["name"] for f in fields
               if f.get("required") and values.get(f["name"]) in (None, "")]
    if missing:
        raise ValueError("缺少必填字段：" + "、".join(missing))

    template = _template_file()
    if out is None:
        out = default_out(values)
    out.parent.mkdir(parents=True, exist_ok=True)
    out = _uniquify(out)
    if template.suffix.lower() not in SUPPORTED:
        out.write_bytes(template.read_bytes())
        return out
    mapping = {"{{" + k + "}}": str(v) for k, v in values.items() if v not in (None, "")}
    hits = rewrite_office(template, out, mapping, fit=True)
    if hits == 0:
        raise ValueError("一个槽位都没替换到——检查 template 里是否还有 {{槽位}}")

    # 残留检查
    leftover = []
    if template.suffix.lower() == ".docx":
        from docx import Document
        doc = Document(str(out))
        for p in doc.paragraphs:
            leftover.extend(re.findall(r"\{\{[^{}]{1,30}\}\}", p.text))
        for t in doc.tables:
            for row in t.rows:
                for c in row.cells:
                    for p in c.paragraphs:
                        leftover.extend(re.findall(r"\{\{[^{}]{1,30}\}\}", p.text))
    if leftover:
        raise ValueError("还有没填的槽位：" + "、".join(sorted(set(leftover))))
    if template.suffix.lower() in TEXT_PARTS:
        for field in fields:
            name = field["name"]
            sample = _text_columns(str(field.get("example") or ""))
            actual = _text_columns(str(values.get(name) or ""))
            if sample and actual > max(sample + 8, sample * 1.5):
                print(f"版式复核：{name} 比原模板示例长，请检查换行、分页或文本框。")
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按模板渲染文档（通用）")
    ap.add_argument("--out")
    ap.add_argument("--set", action="append", default=[], metavar="键=值")
    ap.add_argument("--json")
    args = ap.parse_args(argv)

    values: dict = {}
    if args.json:
        values.update(json.loads(Path(args.json).read_text(encoding="utf-8")))
    for item in args.set:
        if "=" not in item:
            print(f"错误：--set 需要 键=值，收到 {item!r}", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        values[k.strip()] = v.strip()
    if not values:
        print("错误：没有给任何字段", file=sys.stderr)
        return 2

    try:
        out = build(values, Path(args.out) if args.out else None)
    except (ValueError, FileNotFoundError) as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1
    print(f"已生成：{out}")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
