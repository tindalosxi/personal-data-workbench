#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""报销单渲染器 —— 只往 template.xlsx 的 {{槽位}} 里填值，其余一律不动。

设计原则
--------
1. 用 template.xlsx（划槽版）当底稿，复制后填值，绝不改 source.xlsx。
2. 只改 cell.value，不新增/删除行列 —— 合并单元格、列宽、冻结窗格、边框全靠这个。
3. 金额小写写成数字（保留 #,##0.00 格式），大写由脚本按财务口径生成，手写必错。

用法
----
    python render.py --out out.xlsx \
        --set 姓名=王五 --set 部门=市场部 --set 事由=打车费 \
        --set 明细1_日期=2026-12-03 --set 明细1_类别=交通费 \
        --set 明细1_说明=打车去客户处 --set 明细1_金额=386.5

    python render.py --json fields.json          # 不传 --out 自动落到 outputs/{年}/{月}/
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
TEMPLATE = HERE / "template.xlsx"
SOURCE = HERE / "source.xlsx"
FIELDS_JSON = HERE / "fields.json"

DIGITS = "零壹贰叁肆伍陆柒捌玖"
UNITS = ["", "拾", "佰", "仟"]
BIG = ["", "万", "亿", "万亿"]
CN_NUM = "零壹贰叁肆伍陆柒捌玖拾佰仟万亿"


# ---------------------------------------------------------------- 金额大写

def int_to_cn(n: int) -> str:
    """386 -> 叁佰捌拾陆（财务大写，不用"两"，不用"零"占位以外的写法）。"""
    if n == 0:
        return "零"
    groups = []
    s = str(n)
    while s:
        groups.append(s[-4:])
        s = s[:-4]

    out = ""
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        gv = int(g)
        if gv == 0:
            if out and not out.endswith("零"):
                out += "零"
            continue
        part = ""
        pending_zero = False
        for j, ch in enumerate(g):
            d = int(ch)
            pos = len(g) - 1 - j
            if d == 0:
                pending_zero = True
            else:
                if pending_zero and part:
                    part += "零"
                pending_zero = False
                part += DIGITS[d] + UNITS[pos]
        out += part + BIG[i]
    return out.rstrip("零")


def money_cn(amount) -> str:
    """386.5 -> 叁佰捌拾陆元伍角整；386.05 -> 叁佰捌拾陆元零伍分。"""
    cents = int(round(float(amount) * 100))
    if cents == 0:
        return "零元整"
    yuan, rest = divmod(abs(cents), 100)
    jiao, fen = divmod(rest, 10)
    out = (int_to_cn(yuan) + "元") if yuan else ""
    if jiao == 0 and fen == 0:
        out += "整"
    elif fen == 0:
        out += DIGITS[jiao] + "角整"
    elif jiao == 0:
        out += "零" + DIGITS[fen] + "分"
    else:
        out += DIGITS[jiao] + "角" + DIGITS[fen] + "分"
    return out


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


def to_float(value, field: str) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "").replace("元", "")
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"金额字段 {field} 不是数字：{value!r}") from None


def default_out(values: dict) -> Path:
    today = datetime.now()
    base = HERE.parent.parent / "outputs" / str(today.year) / f"{today.month:02d}"
    purpose = (values.get("事由") or "报销").strip()
    safe = re.sub(r"[\\/:*?\"<>|]", "", purpose)[:10]
    return base / f"报销单_{safe}_{today.strftime('%Y%m%d')}.xlsx"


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
    from openpyxl import load_workbook

    if not TEMPLATE.is_file():
        raise FileNotFoundError(f"缺少 {TEMPLATE.name}（划槽版模板），先跑 _build_template.py")

    spec = json.loads(FIELDS_JSON.read_text(encoding="utf-8")) if FIELDS_JSON.is_file() else {}
    field_defs = {f["name"]: f for f in spec.get("fields", [])}

    raw = dict(values)

    # 1. 明细行金额 -> float，合计
    details = []
    for i in (1, 2, 3):
        amt_key = f"明细{i}_金额"
        if raw.get(amt_key) not in (None, ""):
            amount = to_float(raw[amt_key], amt_key)
            raw[amt_key] = amount
            details.append(amount)

    total = None
    if raw.get("合计小写") not in (None, ""):
        total = to_float(raw["合计小写"], "合计小写")
    elif details:
        total = round(sum(details), 2)
    if total is None:
        raise ValueError("缺金额：至少给 明细1_金额 或 合计小写")

    # 2. 日期规范化
    if raw.get("提交日期") in (None, ""):
        raw["提交日期"] = fmt_cn(date.today())
    else:
        raw["提交日期"] = fmt_cn(parse_date(raw["提交日期"]))
    for i in (1, 2, 3):
        key = f"明细{i}_日期"
        if raw.get(key) not in (None, ""):
            raw[key] = fmt_cn(parse_date(raw[key]))

    # 3. 大写、张数
    raw["合计小写"] = total
    raw["合计大写"] = raw.get("合计大写") or money_cn(total)
    if raw.get("发票张数") in (None, ""):
        raw["发票张数"] = 1
    raw["发票张数"] = int(to_float(raw["发票张数"], "发票张数"))

    # 4. 必填校验
    missing = [name for name, meta in field_defs.items()
               if meta.get("required") and meta.get("name") not in raw and name not in raw]
    missing = [n for n in missing if raw.get(n) in (None, "")]
    if missing:
        raise ValueError("缺少必填字段：" + "、".join(missing))

    # 5. 准备替换表：字符串槽位 + 数字槽位
    numeric: dict[str, object] = {"合计小写": total, "发票张数": raw["发票张数"]}
    for i in (1, 2, 3):
        key = f"明细{i}_金额"
        if raw.get(key) not in (None, ""):
            numeric[key] = raw[key]

    text_map: dict[str, str] = {}
    for key, val in raw.items():
        if key in numeric:
            continue
        text_map[key] = "" if val is None else str(val)
    for i in (1, 2, 3):
        for suffix in ("日期", "类别", "说明"):
            text_map.setdefault(f"明细{i}_{suffix}", "")
        text_map.setdefault(f"明细{i}_金额", "")

    # 6. 复制 → 填值 → 保存
    if out is None:
        out = default_out(raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    out = uniquify(out)
    shutil.copyfile(TEMPLATE, out)

    wb = load_workbook(out)
    ws = wb["报销单"]

    hits = 0
    ordered = sorted(text_map.items(), key=lambda kv: -len(kv[0]))
    for row in ws.iter_rows():
        for cell in row:
            value = cell.value
            if not isinstance(value, str) or "{{" not in value:
                continue
            text = value
            for key, val in ordered:
                token = "{{" + key + "}}"
                if token in text:
                    text = text.replace(token, val)
                    hits += 1
            cell.value = text

    # 数字槽位单独写，保住数字格式与右对齐
    for addr, key in (("F4", "合计小写"), ("D4", "发票张数")):
        wbk = "{{%s}}" % key
        if ws[addr].value == wbk:
            ws[addr].value = numeric[key]
            hits += 1
    for i, row_no in ((1, 6), (2, 7), (3, 8)):
        addr = f"E{row_no}"
        key = f"明细{i}_金额"
        if ws[addr].value == "{{%s}}" % key:
            ws[addr].value = numeric.get(key, None)
            hits += 1

    wb.save(out)

    # 7. 残留检查
    wb2 = load_workbook(out)
    leftover = sorted({str(c.value) for row in wb2["报销单"].iter_rows() for c in row
                       if isinstance(c.value, str) and "{{" in c.value})
    if leftover:
        raise ValueError(f"还有没填的槽位：{leftover}（生成件已写出，但不可交付）")
    if hits == 0:
        raise ValueError("一个槽位都没替换到，模板可能没划槽")

    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按模板渲染报销单")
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
    print("  下一步：python scripts/verify.py check data/baselines/报销单.json " + str(out))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
