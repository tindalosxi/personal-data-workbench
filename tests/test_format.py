#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则生成文档的结构验收 —— 不靠肉眼，直接读 docx 的 XML 断言。

检查项：
  页面尺寸/页边距、标题字体字号加粗居中、正文行距与首行缩进、
  一级标题用 Heading 1（目录才抓得到）、目录域、页脚页码域、
  图片数量、加粗 run、下划线 run、表格列数、图注

用法：python tests/test_format.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import docbuild  # noqa: E402
import spec_parse  # noqa: E402

FAILS: list[str] = []
CHECKS = {"pass": 0}


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        CHECKS["pass"] += 1
        print(f"  PASS {name}")
    else:
        FAILS.append(f"{name} {detail}")
        print(f"  FAIL {name} {detail}")


def main() -> int:
    rules = (ROOT / "docs" / "写作规范示例.md").read_text(encoding="utf-8")
    parsed = spec_parse.parse_rules(rules)
    spec = parsed["spec"]
    out = ROOT / "tests" / "_tmp" / "format_check.docx"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    docbuild.build_docx(spec, out)

    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    def east_asia(run):
        rpr = run._element.rPr
        if rpr is None or rpr.rFonts is None:
            return None
        return rpr.rFonts.get(qn("w:eastAsia"))

    doc = Document(str(out))
    sec = doc.sections[0]

    print("页面：")
    check("A4 宽 21cm", abs(sec.page_width.cm - 21.0) < 0.2, f"{sec.page_width.cm:.2f}")
    check("页边距 上 3.7cm", abs(sec.top_margin.cm - 3.7) < 0.05, f"{sec.top_margin.cm:.2f}")
    check("页边距 左 2.8cm", abs(sec.left_margin.cm - 2.8) < 0.05, f"{sec.left_margin.cm:.2f}")

    print("标题：")
    title = next(p for p in doc.paragraphs if p.text.strip() == "灵犀中台一期项目汇报")
    r = title.runs[0]
    check("标题黑体", east_asia(r) == "黑体", str(east_asia(r)))
    check("标题二号(22pt)", r.font.size and abs(r.font.size.pt - 22) < 0.1,
          str(r.font.size.pt if r.font.size else None))
    check("标题加粗", bool(r.bold))
    check("标题居中", title.alignment is not None and int(title.alignment) == 1,
          str(title.alignment))

    print("正文：")
    body = next(p for p in doc.paragraphs if "重复录入" in p.text)
    br = body.runs[0]
    check("正文仿宋_GB2312", east_asia(br) == "仿宋_GB2312", str(east_asia(br)))
    check("正文三号(16pt)", br.font.size and abs(br.font.size.pt - 16) < 0.1)
    check("行距 28 磅", body.paragraph_format.line_spacing is not None
          and abs(float(body.paragraph_format.line_spacing.pt) - 28) < 0.2,
          str(body.paragraph_format.line_spacing))
    check("首行缩进 2 字符", body.paragraph_format.first_line_indent is not None
          and abs(body.paragraph_format.first_line_indent.cm - 1.48) < 0.15,
          f"{body.paragraph_format.first_line_indent.cm:.2f}cm")
    check("两端对齐", int(body.alignment) == 3, str(body.alignment))

    print("标题层级 / 目录：")
    h1 = next(p for p in doc.paragraphs if p.text.strip() == "一、项目背景")
    check("一级标题用 Heading 1", h1.style.name == "Heading 1", h1.style.name)
    xml = doc.element.xml
    check("目录域存在", "TOC \\o" in xml, "没找到 TOC 域")
    check("页脚有 PAGE 域", "PAGE" in doc.sections[0].footer.paragraphs[0]._p.xml)

    print("强调 / 图片 / 表格：")
    bold_runs = [r for p in doc.paragraphs for r in p.runs if r.bold and r.text.strip()]
    check("存在加粗 run", any("重复录入" in r.text for r in bold_runs))
    ul_runs = [r for p in doc.paragraphs for r in p.runs if r.underline]
    check("存在下划线 run", any("重复率下降 62%" in r.text for r in ul_runs),
          str([r.text for r in ul_runs][:3]))
    check("插入了 1 张图片", len(doc.inline_shapes) == 1, str(len(doc.inline_shapes)))
    check("图片宽度约 12cm",
          abs(doc.inline_shapes[0].width.cm - 12) < 0.5,
          f"{doc.inline_shapes[0].width.cm:.2f}")
    check("有表格", len(doc.tables) == 1, str(len(doc.tables)))
    check("表格 3 列", bool(doc.tables) and len(doc.tables[0].columns) == 3)
    check("表头加粗", bool(doc.tables) and any(r.bold for r in doc.tables[0].rows[0].cells[0].paragraphs[0].runs))
    check("图注存在", any(p.text.strip().startswith("图1") for p in doc.paragraphs))

    print("图片锚点：")
    texts = [p.text for p in doc.paragraphs]
    idx_anchor = next(i for i, t in enumerate(texts) if "本季度共交付 3 个系统" in t)
    idx_caption = next(i for i, t in enumerate(texts) if t.strip().startswith("图1"))
    check("图在锚点段之后", idx_caption > idx_anchor, f"{idx_anchor} -> {idx_caption}")

    total = CHECKS["pass"] + len(FAILS)
    print(f"\n{CHECKS['pass']}/{total} 通过")
    if FAILS:
        print("失败项：")
        for f in FAILS:
            print("  -", f)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
