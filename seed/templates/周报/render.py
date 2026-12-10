#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""周报渲染器 —— 复制 template.docx 后按 run 替换槽位，不重排任何段落。

坑（见 data/lessons.md）：
- Word 会把一句话拆成多个 run，直接改 paragraph.text 会清空 rPr，字体全丢。
  这里先按 run 替换；跨 run 的槽位才退回"重建该段"，并明确只重建这一段。
- 槽位没给值的（如只写两条本周工作），填 "—"，不删段落 —— 删段落会改结构。

用法
----
    python render.py --set 姓名=王五 --set 部门=市场部 \
        --set 开始日期=2026-12-01 --set 结束日期=2026-12-07 \
        --set 本周工作1=... --set 本周工作2=...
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
TEMPLATE = HERE / "template.docx"
SOURCE = HERE / "source.docx"
FIELDS_JSON = HERE / "fields.json"

OPTIONAL_BLANK = "—"
ITEM_KEYS = ("本周工作1", "本周工作2", "本周工作3",
             "下周计划1", "下周计划2", "下周计划3")


# ---------------------------------------------------------------- 小工具

def parse_date(value) -> date:
    if isinstance(value, date):
        return value
    text = str(value).strip()
    nums = re.findall(r"\d+", text)
    if len(nums) < 3:
        raise ValueError(f"认不出这个日期：{value}")
    y, mo, d = (int(x) for x in nums[:3])
    return date(y, mo, d)


def fmt_cn(d: date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def fmt_period(start: date, end: date) -> str:
    """2026-12-01 ~ 2026-12-07 -> 2026年12月1日—12月7日（同年不重复年份）。"""
    if start.year == end.year:
        return f"{start.year}年{start.month}月{start.day}日—{end.month}月{end.day}日"
    return f"{fmt_cn(start)}—{fmt_cn(end)}"


def replace_in_paragraphs(paragraphs, mapping: dict[str, str]) -> int:
    hits = 0
    ordered = sorted(mapping.items(), key=lambda kv: -len(kv[0]))
    for para in paragraphs:
        runs = para.runs
        if not runs:
            continue
        for key, val in ordered:
            token = "{{" + key + "}}"
            if any(token in r.text for r in runs):
                for r in runs:
                    if token in r.text:
                        r.text = r.text.replace(token, val)
                        hits += 1
                continue
            # 跨 run 的情况：合并文本后重建这一段（只这一段的格式靠并回的 run 保）
            joined = "".join(r.text for r in runs)
            if token not in joined:
                continue
            runs[0].text = joined.replace(token, val)
            for r in runs[1:]:
                r.text = ""
            hits += 1
    return hits


def default_out(values: dict) -> Path:
    today = datetime.now()
    base = HERE.parent.parent / "outputs" / str(today.year) / f"{today.month:02d}"
    if values.get("开始日期") and values.get("结束日期"):
        try:
            s = parse_date(values["开始日期"]).strftime("%Y%m%d")
            e = parse_date(values["结束日期"]).strftime("%Y%m%d")
            return base / f"周报_{s}-{e}.docx"
        except ValueError:
            pass
    return base / f"周报_{today.strftime('%Y%m%d')}.docx"


def uniquify(out: Path) -> Path:
    if not out.exists():
        return out
    stem, suffix = out.stem, out.suffix
    n = 2
    while True:
        cand = out.with_name(f"{stem}_{n}{suffix}")
        if not cand.exists():
            return cand
        n += 1


# ---------------------------------------------------------------- 主流程

def build(values: dict, out: Path | None = None) -> Path:
    from docx import Document

    if not TEMPLATE.is_file():
        raise FileNotFoundError(f"缺少 {TEMPLATE.name}（划槽版模板），先跑 _build_template.py")

    spec = json.loads(FIELDS_JSON.read_text(encoding="utf-8")) if FIELDS_JSON.is_file() else {}
    field_defs = {f["name"]: f for f in spec.get("fields", [])}

    raw = dict(values)

    # 1. 周期：给了起止日期就自动算，与手填的周期串互斥
    if raw.get("开始日期") and raw.get("结束日期"):
        start, end = parse_date(raw["开始日期"]), parse_date(raw["结束日期"])
        if end < start:
            raise ValueError("结束日期必须不早于开始日期")
        raw.setdefault("周期", fmt_period(start, end))
    if raw.get("周期"):
        raw["周期"] = str(raw["周期"]).strip()

    # 2. 填写日期
    raw["填写日期"] = (fmt_cn(parse_date(raw["填写日期"]))
                       if raw.get("填写日期") else fmt_cn(date.today()))

    # 3. 可选条目：没给就填"—"
    for key in ITEM_KEYS:
        if raw.get(key) in (None, ""):
            raw[key] = OPTIONAL_BLANK

    # 4. 必填校验
    missing = [f["name"] for f in field_defs.values()
               if f.get("required") and raw.get(f["name"]) in (None, "")]
    if missing:
        raise ValueError("缺少必填字段：" + "、".join(missing))

    # 5. 复制 → 替换 → 保存
    if out is None:
        out = default_out(raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    out = uniquify(out)
    shutil.copyfile(TEMPLATE, out)

    doc = Document(str(out))
    hits = replace_in_paragraphs(doc.paragraphs, raw)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                hits += replace_in_paragraphs(cell.paragraphs, raw)
    for sec in doc.sections:
        for part in (sec.header, sec.footer):
            hits += replace_in_paragraphs(part.paragraphs, raw)
    doc.save(str(out))

    leftover = residual_tokens(doc)
    if leftover:
        raise ValueError(f"还有没填的槽位：{leftover}（生成件已写出，但不可交付）")
    if hits == 0:
        raise ValueError("一个槽位都没替换到，模板可能没划槽")

    return out


def residual_tokens(doc) -> list[str]:
    found: list[str] = []
    for para in doc.paragraphs:
        found.extend(re.findall(r"\{\{[^{}]{1,30}\}\}", para.text))
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    found.extend(re.findall(r"\{\{[^{}]{1,30}\}\}", para.text))
    return sorted(set(found))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按模板渲染工作周报")
    ap.add_argument("--out", help="输出路径，缺省自动落到 data/outputs/{年}/{月}/")
    ap.add_argument("--set", action="append", default=[], metavar="键=值")
    ap.add_argument("--json", help="从 JSON 文件读字段")
    args = ap.parse_args(argv)

    values: dict = {}
    if args.json:
        values.update(json.loads(Path(args.json).read_text(encoding="utf-8")))
    for item in args.set:
        if "=" not in item:
            print(f"错误：--set 需要 键=值 形式，收到 {item!r}", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        values[k.strip()] = v.strip()
    if not values:
        print("错误：没有给任何字段。用 --set 键=值 或 --json 文件", file=sys.stderr)
        return 2

    try:
        out = build(values, Path(args.out) if args.out else None)
    except (ValueError, FileNotFoundError) as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1

    print(f"已生成：{out}")
    print(f"  字段：{'、'.join(f'{k}={v}' for k, v in values.items())}")
    print("  下一步：python scripts/verify.py check data/baselines/周报.json " + str(out))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
