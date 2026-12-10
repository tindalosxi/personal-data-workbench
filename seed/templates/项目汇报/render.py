#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目汇报 PPT 渲染器 —— 复制 template.pptx 后按占位符换文字，不动位置与版式。

坑（见 data/lessons.md）：
- 别按文本框出现顺序猜占位符。本脚本只遍历真实 placeholder，遍历顺序无关，
  因为每个占位符里就是 {{槽位}} 本身，不需要"猜第几个"。
- 只改 run.text，改 shape.text_frame.text 会重建段落，字号字体会被重置。
- 页数与占位符位置由 verify.py 比对，任何 add_slide / 移动都会 FAIL。

用法
----
    python render.py --set 项目名=灵犀中台一期 --set 汇报人=王五 ...
    python render.py --json fields.json --out out.pptx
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
TEMPLATE = HERE / "template.pptx"
SOURCE = HERE / "source.pptx"
FIELDS_JSON = HERE / "fields.json"


def parse_date(value) -> date:
    if isinstance(value, date):
        return value
    nums = re.findall(r"\d+", str(value))
    if len(nums) < 3:
        raise ValueError(f"认不出这个日期：{value}")
    y, mo, d = (int(x) for x in nums[:3])
    return date(y, mo, d)


def fmt_cn(d: date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def replace_in_shapes(prs, mapping: dict[str, str]) -> int:
    hits = 0
    ordered = sorted(mapping.items(), key=lambda kv: -len(kv[0]))
    for slide in prs.slides:
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            for para in shape.text_frame.paragraphs:
                for run in para.runs:
                    for key, val in ordered:
                        token = "{{" + key + "}}"
                        if token in run.text:
                            run.text = run.text.replace(token, val)
                            hits += 1
    return hits


def residual_tokens(prs) -> list[str]:
    found: list[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                found.extend(re.findall(r"\{\{[^{}]{1,30}\}\}",
                                        shape.text_frame.text))
    return sorted(set(found))


def default_out(values: dict) -> Path:
    today = datetime.now()
    base = HERE.parent.parent / "outputs" / str(today.year) / f"{today.month:02d}"
    name = str(values.get("项目名") or "项目")
    safe = re.sub(r"[\\/:*?\"<>|]", "", name)[:12]
    return base / f"项目汇报_{safe}_{today.strftime('%Y%m%d')}.pptx"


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


def build(values: dict, out: Path | None = None) -> Path:
    from pptx import Presentation

    if not TEMPLATE.is_file():
        raise FileNotFoundError(f"缺少 {TEMPLATE.name}（划槽版模板），先跑 _build_template.py")

    spec = json.loads(FIELDS_JSON.read_text(encoding="utf-8")) if FIELDS_JSON.is_file() else {}
    field_defs = {f["name"]: f for f in spec.get("fields", [])}

    raw = dict(values)
    raw["汇报日期"] = (fmt_cn(parse_date(raw["汇报日期"]))
                       if raw.get("汇报日期") else fmt_cn(date.today()))

    # 可选条目没给就填"—"：不删占位符、不删页，否则页数/坐标契约就破了
    for key in ("背景2", "背景3", "进展2", "进展3", "风险2", "风险3"):
        if raw.get(key) in (None, ""):
            raw[key] = "—"

    missing = [f["name"] for f in field_defs.values()
               if f.get("required") and raw.get(f["name"]) in (None, "")]
    if missing:
        raise ValueError("缺少必填字段：" + "、".join(missing))

    if out is None:
        out = default_out(raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    out = uniquify(out)
    shutil.copyfile(TEMPLATE, out)

    prs = Presentation(str(out))
    hits = replace_in_shapes(prs, {k: str(v) for k, v in raw.items()})
    prs.save(str(out))

    leftover = residual_tokens(prs)
    if leftover:
        raise ValueError(f"还有没填的槽位：{leftover}（生成件已写出，但不可交付）")
    if hits == 0:
        raise ValueError("一个槽位都没替换到，模板可能没划槽")
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按模板渲染项目汇报")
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
    print("  下一步：python scripts/verify.py check data/baselines/项目汇报.json " + str(out))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
