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
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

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


# ---------------------------------------------------------------- docx

def replace_text_runs(runs, mapping) -> int:
    """按原文匹配，保留命中范围之外的文字及其样式。"""
    original = "".join(run.text for run in runs)
    if not original or not mapping:
        return 0
    pattern = re.compile("|".join(re.escape(text) for text in sorted(mapping, key=len, reverse=True)))
    matches = list(pattern.finditer(original))
    bounds = []
    offset = 0
    for run in runs:
        end = offset + len(run.text)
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
            run.text = run.text[:left] + replacement + run.text[right:]
            replacement = ""
    return len(matches)


def _replace_in_paragraphs(paragraphs, mapping) -> int:
    tokens = {"{{" + key + "}}": val for key, val in mapping.items()}
    return sum(replace_text_runs(para.runs, tokens) for para in paragraphs)


def _render_docx(template: Path, out: Path, mapping) -> int:
    from docx import Document
    doc = Document(str(template))
    hits = _replace_in_paragraphs(doc.paragraphs, mapping)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                hits += _replace_in_paragraphs(cell.paragraphs, mapping)
    for sec in doc.sections:
        for part in (sec.header, sec.footer):
            hits += _replace_in_paragraphs(part.paragraphs, mapping)
    doc.save(str(out))
    return hits


def _render_xlsx(template: Path, out: Path, mapping) -> int:
    from openpyxl import load_workbook
    wb = load_workbook(template)
    hits = 0
    ordered = sorted(mapping.items(), key=lambda kv: -len(kv[0]))
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type != "s" or not isinstance(cell.value, str) or "{{" not in cell.value:
                    continue
                text = cell.value
                for key, val in ordered:
                    token = "{{" + key + "}}"
                    if token in text:
                        text = text.replace(token, val)
                        hits += 1
                cell.value = text
                cell.data_type = "s"
    wb.save(out)
    return hits


def _render_pptx(template: Path, out: Path, mapping) -> int:
    from pptx import Presentation
    prs = Presentation(str(template))
    hits = 0
    for slide in prs.slides:
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            hits += _replace_in_paragraphs(shape.text_frame.paragraphs, mapping)
    prs.save(str(out))
    return hits


RENDERERS = {".docx": _render_docx, ".xlsx": _render_xlsx, ".pptx": _render_pptx}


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
    shutil.copyfile(template, out)

    renderer = RENDERERS.get(template.suffix.lower())
    if renderer is None:
        return out
    mapping = {k: str(v) for k, v in values.items() if v not in (None, "")}
    hits = renderer(template, out, mapping)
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
