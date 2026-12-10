#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify.py 的自测 / 回归。

做四件事：
  1. 造一份"模板原件"（请假条），跑 snapshot
  2. 造一份"正确生成件" → check 必须通过
  3. 造一份"残留占位符" → check 必须失败
  4. 造一份"换掉字体"   → check 必须失败

用法：python tests/selftest.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / "tests" / "_tmp"
VERIFY = ROOT / "scripts" / "verify.py"

TITLE_FONT = "黑体"
BODY_FONT = "仿宋_GB2312"


def set_run_font(run, name: str, size_pt: float) -> None:
    run.font.name = name
    run.font.size = Pt(size_pt)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), "Times New Roman")
    rfonts.set(qn("w:hAnsi"), "Times New Roman")


def build_template(path: Path) -> None:
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(3.7)
    sec.bottom_margin = Cm(3.5)
    sec.left_margin = Cm(2.8)
    sec.right_margin = Cm(2.6)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run_font(p.add_run("请  假  条"), TITLE_FONT, 22)

    p = doc.add_paragraph()
    set_run_font(p.add_run("尊敬的领导："), BODY_FONT, 16)

    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Cm(1.12)
    set_run_font(
        p.add_run("本人李四，因家中有事，需请假叁天，时间为2026年12月10日至2026年12月12日，望批准。"),
        BODY_FONT, 16,
    )

    p = doc.add_paragraph()
    set_run_font(p.add_run("申请人：李四"), BODY_FONT, 16)
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    p = doc.add_paragraph()
    set_run_font(p.add_run("2026年12月8日"), BODY_FONT, 16)
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    table = doc.add_table(rows=3, cols=2)
    table.style = "Table Grid"
    data = [("姓名", "李四"), ("部门", "技术部"), ("请假天数", "3天")]
    for row, (k, v) in zip(table.rows, data):
        set_run_font(row.cells[0].paragraphs[0].add_run(k), BODY_FONT, 16)
        set_run_font(row.cells[1].paragraphs[0].add_run(v), BODY_FONT, 16)

    doc.save(path)


def replace_runs(doc: Document, mapping: dict[str, str]) -> None:
    """按 run 替换，保住格式（这正是真实生成该用的方式）。"""
    for para in doc.paragraphs:
        for run in para.runs:
            for old, new in mapping.items():
                if old in run.text:
                    run.text = run.text.replace(old, new)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for run in para.runs:
                        for old, new in mapping.items():
                            if old in run.text:
                                run.text = run.text.replace(old, new)


def run_verify(*args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(VERIFY), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def main() -> int:
    if TMP.exists():
        shutil.rmtree(TMP)
    TMP.mkdir(parents=True)

    tpl = TMP / "请假条_原件.docx"
    build_template(tpl)
    baseline = TMP / "请假条.json"

    code, out = run_verify("snapshot", str(tpl), str(baseline))
    print("— snapshot —")
    print(out.strip())
    if code != 0:
        return 1

    # 正确件
    good = TMP / "请假条_请假_20261208.docx"
    doc = Document(tpl)
    replace_runs(doc, {
        "李四": "王五",
        "技术部": "市场部",
        "2026年12月10日": "2027年1月5日",
        "2026年12月12日": "2027年1月7日",
        "2026年12月8日": "2027年1月1日",
    })
    doc.save(good)

    # 占位符残留件
    bad_ph = TMP / "坏_占位符.docx"
    doc = Document(tpl)
    replace_runs(doc, {"李四": "{{姓名}}"})
    doc.save(bad_ph)

    # 换字体件
    bad_font = TMP / "坏_字体.docx"
    doc = Document(tpl)
    for para in doc.paragraphs:
        for run in para.runs:
            set_run_font(run, "微软雅黑", 16)
    doc.save(bad_font)

    cases = [
        ("正确生成件应通过", good, 0),
        ("占位符残留应失败", bad_ph, 1),
        ("换字体应失败", bad_font, 1),
    ]

    failed = 0
    for title, target, expect in cases:
        code, out = run_verify("check", str(baseline), str(target))
        ok = code == expect
        print(f"\n— {title} — 期望退出码 {expect}，实际 {code}  {'OK' if ok else 'MISMATCH'}")
        print(out.strip())
        if not ok:
            failed += 1

    print("\n" + "=" * 60)
    if failed:
        print(f"自测失败：{failed} 项不符合预期")
        return 1
    print("自测通过：verify.py 能区分正确件与走样件")

    # 清理临时件；想看坏文件长什么样就加 --keep
    if "--keep" not in sys.argv and TMP.exists():
        shutil.rmtree(TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
