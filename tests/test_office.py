#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xlsx / pptx 规则生成的结构验收。

xlsx：表头加粗+底色+居中、冻结首行、自动筛选、列宽、金额两位小数、日期格式、
      打印横向、数据行数
pptx：页数、16:9 尺寸、封面标题、内容页标题与要点、页码、字号

用法：python tests/test_office.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import docbuild  # noqa: E402
import spec_parse  # noqa: E402

FAILS: list[str] = []
PASS = {"n": 0}


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        PASS["n"] += 1
        print(f"  PASS {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name} {detail}")


def build(rules_name: str, out_name: str) -> Path:
    text = (ROOT / "docs" / rules_name).read_text(encoding="utf-8")
    spec = spec_parse.parse_rules(text)["spec"]
    out = ROOT / "tests" / "_tmp" / out_name
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    return docbuild.build(spec, out)


def test_xlsx() -> None:
    print("Excel：")
    out = build("写作规范-Excel示例.md", "费用明细.xlsx")
    from openpyxl import load_workbook

    ws = load_workbook(out).active
    check("工作表名", ws.title == "费用明细", ws.title)
    check("表头加粗", ws["A1"].font.bold is True)
    check("表头底色", str(ws["A1"].fill.fgColor.rgb).endswith("E8EEF7"),
          str(ws["A1"].fill.fgColor.rgb))
    check("表头居中", ws["A1"].alignment.horizontal == "center")
    check("冻结首行", ws.freeze_panes == "A2", str(ws.freeze_panes))
    check("自动筛选", ws.auto_filter.ref is not None and "A1" in ws.auto_filter.ref,
          str(ws.auto_filter.ref))
    check("列宽 A≥14（日期列自动放宽）", ws.column_dimensions["A"].width >= 14,
          str(ws.column_dimensions["A"].width))
    check("列宽 B=22", abs(ws.column_dimensions["B"].width - 22) < 0.6)
    check("金额两位小数", ws["C2"].number_format == "#,##0.00", ws["C2"].number_format)
    check("金额右对齐", ws["C2"].alignment.horizontal == "right")
    check("日期格式", ws["A2"].number_format == "yyyy-mm-dd", ws["A2"].number_format)
    check("打印横向", ws.page_setup.orientation == "landscape", ws.page_setup.orientation)
    check("4 行数据", ws.max_row == 5, str(ws.max_row))


def test_pptx() -> None:
    print("PPT：")
    out = build("写作规范-PPT示例.md", "汇报.pptx")
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation(str(out))
    slides = list(prs.slides)
    check("4 页", len(slides) == 4, str(len(slides)))
    check("16:9 宽 13.33 英寸", abs(prs.slide_width / Inches(1) - 13.333) < 0.05,
          f"{prs.slide_width / Inches(1):.3f}")

    def all_text(slide) -> str:
        parts = []
        for sh in slide.shapes:
            if sh.has_text_frame:
                parts.append(sh.text_frame.text)
        return "\n".join(parts)

    check("封面标题", "灵犀中台一期汇报" in all_text(slides[0]))
    check("封面副标题", "市场部" in all_text(slides[0]))
    check("内容页标题", "一、项目背景" in all_text(slides[1]))
    check("内容页要点", "6 个业务系统" in all_text(slides[1]))
    check("要点带项目符号", "•" in all_text(slides[1]))
    check("第 2 页有页码", "2" in all_text(slides[1]))
    check("封面无页码", not all_text(slides[0]).strip().endswith("1"))

    sizes = []
    for sh in slides[1].shapes:
        if sh.has_text_frame:
            for para in sh.text_frame.paragraphs:
                for run in para.runs:
                    if run.font.size:
                        sizes.append(round(run.font.size.pt))
    check("标题字号 32", 32 in sizes, str(sorted(set(sizes))))
    check("正文字号 20", 20 in sizes, str(sorted(set(sizes))))


def main() -> int:
    test_xlsx()
    test_pptx()
    total = PASS["n"] + len(FAILS)
    print(f"\n{PASS['n']}/{total} 通过")
    if FAILS:
        print("失败：" + "、".join(FAILS))
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
