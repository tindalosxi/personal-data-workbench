#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""请假条渲染器 —— 只替换 {{槽位}}，不重排任何格式。

设计原则
--------
1. 用 template.docx（划槽版）当底稿，**复制**后替换，绝不改原件。
2. 只改 run.text，不碰 rPr / 段落属性 / 表格结构 —— 这是保真的全部秘密。
3. 同一个事实两种写法（正文"叁天" vs 表格"3天"）由本脚本自动处理，
   不要试图在模板里统一，那是原件的样子。

用法
----
    # 逐个指定
    python render.py --out out.docx \
        --set 姓名=王五 --set 部门=市场部 --set 事由=家中有事 \
        --set 开始日期=2027-01-05 --set 结束日期=2027-01-07

    # 从 JSON 读（键是槽位名，值可以是字符串或数字）
    python render.py --json my_fields.json --out out.docx

    # 不传 --out 时，自动按 output_pattern 落到 data/outputs/{年}/{月}/
    python render.py --set 姓名=王五 ...

日期可以写成 2027-01-05 / 2027/1/5 / 2027年1月5日，都能识别。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "template.docx"
SOURCE = HERE / "source.docx"
FIELDS_JSON = HERE / "fields.json"

DAXIE = "零壹贰叁肆伍陆柒捌玖"


# ---------------------------------------------------------------- 小工具

def to_daxie(n: int) -> str:
    """3 -> 叁，15 -> 拾伍。请假条正文用大写中文数字。"""
    if n < 0:
        raise ValueError("天数不能为负")
    if n < 10:
        return DAXIE[n]
    if n == 10:
        return "拾"
    if n < 20:
        return "拾" + DAXIE[n - 10]
    if n < 100:
        tens, ones = divmod(n, 10)
        return DAXIE[tens] + "拾" + (DAXIE[ones] if ones else "")
    return str(n)


def parse_date(value) -> date:
    """接受 2027-01-05 / 2027/1/5 / 2027年1月5日 / date 对象。"""
    if isinstance(value, date):
        return value
    text = str(value).strip()
    nums = re.findall(r"\d+", text)
    if len(nums) < 3:
        raise ValueError(f"认不出这个日期：{value}")
    y, mo, d = (int(x) for x in nums[:3])
    return date(y, mo, d)


def fmt_cn(d: date) -> str:
    """2027-01-05 -> 2027年1月5日（月日不补零，与原件一致）。"""
    return f"{d.year}年{d.month}月{d.day}日"


def replace_in_paragraphs(paragraphs, mapping: dict[str, str]) -> int:
    """在 run 级别替换占位符，返回命中次数。

    为什么不直接改 paragraph.text：那会清空所有 run 的 rPr，字体字号全丢。
    """
    hits = 0
    # 长槽位名优先，避免 {{姓名}} 与 {{姓名全称}} 互踩
    ordered = sorted(mapping.items(), key=lambda kv: len(kv[0]), reverse=True)
    for para in paragraphs:
        for run in para.runs:
            for key, val in ordered:
                token = "{{" + key + "}}"
                if token in run.text:
                    run.text = run.text.replace(token, val)
                    hits += 1
    return hits


# ---------------------------------------------------------------- 主流程

def build(values: dict, out: Path | None = None) -> Path:
    """把 values 填进模板，返回生成的文件路径。"""
    from docx import Document  # 延迟导入，--help 时不报错

    if not TEMPLATE.is_file():
        raise FileNotFoundError(
            f"缺少 {TEMPLATE.name}（划槽版模板）。"
            "请先按 spec.md 第四节从 source.docx 生成它。"
        )

    spec = json.loads(FIELDS_JSON.read_text(encoding="utf-8")) if FIELDS_JSON.is_file() else {}
    field_defs = {f["name"]: f for f in spec.get("fields", [])}

    # 1. 日期规范化
    merged: dict[str, str] = {}
    start = end = None
    for key in ("开始日期", "结束日期", "填写日期"):
        if key in values and values[key] not in (None, ""):
            merged[key] = fmt_cn(parse_date(values[key]))
    if "开始日期" in values:
        start = parse_date(values["开始日期"])
    if "结束日期" in values:
        end = parse_date(values["结束日期"])
    if "填写日期" not in merged:
        merged["填写日期"] = fmt_cn(date.today())

    # 2. 天数：显式给了就用，否则按区间算（含首尾）
    days = None
    if start and end:
        days = (end - start).days + 1
        if days <= 0:
            raise ValueError("结束日期必须不早于开始日期")
    if days is not None:
        merged.setdefault("天数", to_daxie(days) + "天")
        merged.setdefault("天数_表格", f"{days}天")

    # 3. 其余字段原样转字符串
    for key, val in values.items():
        if key in merged or val in (None, ""):
            continue
        merged[key] = str(val)

    # 4. 校验必填
    missing = [name for name, meta in field_defs.items()
               if meta.get("required") and name not in merged]
    if missing:
        raise ValueError("缺少必填字段：" + "、".join(missing))

    # 5. 复制 → 替换 → 保存
    if out is None:
        out = default_out(merged)
    out.parent.mkdir(parents=True, exist_ok=True)
    out = uniquify(out)  # 绝不覆盖已有文件
    shutil.copyfile(TEMPLATE, out)

    doc = Document(str(out))
    hits = replace_in_paragraphs(doc.paragraphs, merged)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                hits += replace_in_paragraphs(cell.paragraphs, merged)
    for section in doc.sections:
        for part in (section.header, section.footer):
            hits += replace_in_paragraphs(part.paragraphs, merged)

    doc.save(str(out))

    leftover = residual_tokens(doc)
    if leftover:
        raise ValueError(f"还有没填的槽位：{leftover}（生成件已写出，但不可交付）")
    if hits == 0:
        raise ValueError("一个槽位都没替换到，模板可能没划槽")

    return out


def uniquify(out: Path) -> Path:
    """目标已存在就加 _2、_3，绝不覆盖用户已有的产出物。"""
    if not out.exists():
        return out
    stem, suffix = out.stem, out.suffix
    n = 2
    while True:
        candidate = out.with_name(f"{stem}_{n}{suffix}")
        if not candidate.exists():
            return candidate
        n += 1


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


def default_out(values: dict) -> Path:
    today = datetime.now()
    base = HERE.parent.parent / "outputs" / str(today.year) / f"{today.month:02d}"
    purpose = (values.get("事由") or "请假").strip()
    safe = re.sub(r"[\\/:*?\"<>|]", "", purpose)[:10]
    return base / f"请假条_{safe}_{today.strftime('%Y%m%d')}.docx"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按模板渲染请假条")
    ap.add_argument("--out", help="输出路径，缺省自动落到 data/outputs/{年}/{月}/")
    ap.add_argument("--set", action="append", default=[], metavar="键=值",
                    help="设置字段，可重复，如 --set 姓名=王五")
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
    print("  下一步：python scripts/verify.py check <基线> " + str(out))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
