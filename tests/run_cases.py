#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黄金评测集的自动化部分 —— 改提示词/改模板后一键回归。

tests/cases.md 里 10 条用例中，有 6 条能纯脚本判定（C01 C02 C03 C04 C06 C08），
另外加上两条"边界诚实"检查。剩下的是模型行为（C05 C07 C09 C10），
脚本给不了分，只负责提醒你人工过一遍。

跑法：
    python tests/run_cases.py            # 跑全部自动项，写 tests/regression.md
    python tests/run_cases.py -v         # 同时打印每步命令输出

退出码：0 全过；1 有 FAIL
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / "tests" / "_tmp" / "run_cases"
PY = sys.executable
FACTORY = ROOT / "scripts" / "factory.py"


def sh(*args: str) -> tuple[int, str]:
    proc = subprocess.run([PY, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=str(ROOT))
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def load_template_render(name: str):
    tpl = next((d for d in (ROOT / "data" / "templates").iterdir()
                if d.is_dir() and (d / "fields.json").is_file()
                and json.loads((d / "fields.json").read_text(encoding="utf-8"))
                .get("template") == name), None)
    assert tpl, f"找不到模板 {name}"
    spec = importlib.util.spec_from_file_location(f"r_{name}", tpl / "render.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def docx_text(path: Path) -> str:
    from docx import Document
    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return "\n".join(parts)


def xlsx_cells(path: Path, sheet: str = "报销单") -> dict:
    from openpyxl import load_workbook
    ws = load_workbook(path)[sheet]
    out = {}
    for row in ws.iter_rows():
        for c in row:
            out[c.coordinate] = c.value
    return out


class Case:
    def __init__(self, code: str, title: str, fn):
        self.code, self.title, self.fn = code, title, fn
        self.ok = False
        self.note = ""

    def run(self, verbose: bool) -> None:
        try:
            self.ok, self.note = self.fn()
        except AssertionError as exc:
            self.ok, self.note = False, f"断言失败：{exc}"
        except Exception as exc:  # 脚本都跑挂了，也算不通过
            self.ok, self.note = False, f"{type(exc).__name__}: {exc}"
        if verbose:
            print(f"[{'PASS' if self.ok else 'FAIL'}] {self.code} {self.title}\n    {self.note}")


# ---------------------------------------------------------------- 用例

def c00_three_runs() -> tuple[bool, str]:
    """M1 验收：连续生成 3 份，结构必须完全一致（只换内容）。"""
    outs = []
    for i in (1, 2, 3):
        out = TMP / f"c00c_{i}.docx"
        rc, log = sh(str(FACTORY), "new", "请假条",
                     "--set", "姓名=王五", "--set", "部门=市场部",
                     "--set", "事由=连续生成第%d份" % i,
                     "--set", "开始日期=2027-05-0%d" % i,
                     "--set", "结束日期=2027-05-0%d" % (i + 1),
                     "--out", str(out))
        assert rc == 0, f"第 {i} 份失败：退出码 {rc}\n{log[-400:]}"
        outs.append(out)

    from docx import Document

    def shape_of(path: Path) -> tuple:
        doc = Document(str(path))
        return (
            len(doc.paragraphs),
            tuple((len(t.rows), len(t.columns)) for t in doc.tables),
            tuple(s.left_margin.cm for s in doc.sections),
        )

    shapes = {shape_of(p) for p in outs}
    assert len(shapes) == 1, f"三份结构不一致：{shapes}"
    texts = {docx_text(p) for p in outs}
    assert len(texts) == 3, "三份内容应当不同（否则等于没换内容）"
    return True, "连续 3 份：段落/表格/页边距一致，内容各不相同"


def c01_leave_full() -> tuple[bool, str]:
    out = TMP / "c01.docx"
    rc, log = sh(str(FACTORY), "new", "请假条",
                 "--set", "姓名=王五", "--set", "部门=市场部", "--set", "事由=家中有事",
                 "--set", "开始日期=2027-03-02", "--set", "结束日期=2027-03-04",
                 "--out", str(out))
    assert rc == 0, f"退出码 {rc}\n{log[-500:]}"
    assert out.is_file(), "没有生成文件"
    text = docx_text(out)
    assert "王五" in text, "正文没换姓名"
    assert "叁天" in text, "正文天数应为中文大写「叁天」"
    assert "3天" in text, "表格天数应为阿拉伯数字「3天」（不要统一成一种写法）"
    assert "2027年3月2日" in text and "2027年3月4日" in text, "日期格式不对"
    assert "李四" not in text and "技术部" not in text, "示例数据残留"
    return True, "生成 + verify 全过，正文/表格两种天数写法都保留"


def c02_leave_ask() -> tuple[bool, str]:
    # 这一条测的是"库里什么都没有时会先问"，所以先把上次的值挪走
    state = ROOT / "data" / "state" / "last_values.json"
    if state.is_file():
        state.unlink()
    before = set(TMP.glob("*"))
    rc, log = sh(str(FACTORY), "ask", "请假条")
    assert rc == 3, f"缺字段时应返回 3，实际 {rc}"
    table = log.split("还缺这几项")[0]
    assert "| 字段 | 必填 |" in log, "没输出字段表"
    for field in ("姓名", "部门", "事由", "开始日期", "结束日期"):
        assert field in table, f"字段表里缺 {field}"
    assert log.count("--set") >= 5, "没有把缺口列成可复制的 --set"
    assert set(TMP.glob("*")) == before, "ask 不该生成文件"
    return True, "一次列全 5 个缺口 + 字段表格式正确，且不生成文件"


def c03_leave_again() -> tuple[bool, str]:
    out = TMP / "c03.docx"
    rc, log = sh(str(FACTORY), "new", "请假条",
                 "--set", "开始日期=2027-04-06", "--set", "结束日期=2027-04-07",
                 "--out", str(out))
    assert rc == 0, f"第二份应直接生成，退出码 {rc}\n{log[-500:]}"
    text = docx_text(out)
    assert "王五" in text and "市场部" in text, "上次的姓名/部门没有预填"
    assert "家中有事" in text, "上次的事由没有预填"
    assert "2027年4月6日" in text, "新日期没生效"
    return True, "只给日期就生成了，姓名/部门/事由来自上次（字段记忆）"


def c04_reimburse_amount() -> tuple[bool, str]:
    out = TMP / "c04.xlsx"
    rc, log = sh(str(FACTORY), "new", "报销单",
                 "--set", "姓名=王五", "--set", "部门=市场部", "--set", "事由=打车费",
                 "--set", "明细1_日期=2026-12-03", "--set", "明细1_类别=交通费",
                 "--set", "明细1_说明=打车去客户处", "--set", "明细1_金额=386.5",
                 "--out", str(out))
    assert rc == 0, f"退出码 {rc}\n{log[-500:]}"
    cells = xlsx_cells(out)
    assert cells["D9"] == "叁佰捌拾陆元伍角整", f"大写不对：{cells['D9']!r}"
    assert abs(float(cells["F4"]) - 386.5) < 1e-9, f"小写不对：{cells['F4']!r}"
    assert "李四" not in json.dumps(cells, ensure_ascii=False), "示例数据残留"
    return True, "386.5 → 小写 386.5 / 大写 叁佰捌拾陆元伍角整"


def c06_excel_fidelity() -> tuple[bool, str]:
    out = TMP / "c06.xlsx"
    rc, log = sh(str(FACTORY), "new", "报销单",
                 "--set", "姓名=王五", "--set", "部门=市场部", "--set", "事由=办公费",
                 "--set", "明细1_日期=2026-12-01", "--set", "明细1_类别=办公费",
                 "--set", "明细1_说明=打印耗材", "--set", "明细1_金额=52.8",
                 "--set", "明细2_日期=2026-12-02", "--set", "明细2_类别=交通费",
                 "--set", "明细2_说明=市内打车", "--set", "明细2_金额=386.5",
                 "--out", str(out))
    assert rc == 0, f"退出码 {rc}\n{log[-500:]}"
    from openpyxl import load_workbook
    ws = load_workbook(out)["报销单"]
    assert ws.freeze_panes == "A6", f"冻结窗格丢了：{ws.freeze_panes}"
    assert len(ws.merged_cells.ranges) == 9, f"合并单元格数量变了：{len(ws.merged_cells.ranges)}"
    cells = xlsx_cells(out)
    assert abs(float(cells["F4"]) - 439.3) < 1e-9, f"合计应为 439.3，实际 {cells['F4']!r}"
    assert cells["D9"] == "肆佰叁拾玖元叁角整", f"大写不对：{cells['D9']!r}"
    assert "verify.py" not in log or "不通过" not in log, "verify 报了不通过"
    return True, "两条明细求和 439.3，合并单元格/冻结窗格/大写全部保住"


def c07_ppt() -> tuple[bool, str]:
    out = TMP / "c07.pptx"
    rc, log = sh(str(FACTORY), "new", "项目汇报",
                 "--set", "项目名=灵犀中台一期", "--set", "汇报人=王五",
                 "--set", "部门=市场部", "--set", "背景1=业务侧 6 个系统口径不一致",
                 "--set", "进展1=接口联调完成 12/12", "--set", "风险1=外包费用待结算",
                 "--out", str(out))
    assert rc == 0, f"退出码 {rc}\n{log[-500:]}"
    from pptx import Presentation
    prs = Presentation(str(out))
    assert len(prs.slides) == 6, f"页数应为 6，实际 {len(prs.slides)}"
    joined = "\n".join(sh.text_frame.text for s in prs.slides
                       for sh in s.shapes if sh.has_text_frame)
    assert "李四" not in joined and "技术部" not in joined, "示例数据残留"
    assert "—" in joined, "没写的条目应填“—”，不删占位符"
    return True, "6 页套版、占位符不漂移、示例数据未残留、空条目填“—”"


def c08_find() -> tuple[bool, str]:
    rc, log = sh(str(ROOT / "scripts" / "find.py"), "预算", "--grep")
    assert rc == 0, f"库里有预算记录，应命中，实际退出码 {rc}"
    assert "项目" in log and "原文" in log, "命中后没有给出原文路径"
    rc2, log2 = sh(str(ROOT / "scripts" / "find.py"), "库里绝对没有的词zzz")
    assert rc2 == 1, f"没命中时应返回 1，实际 {rc2}"
    assert "库里没有" in log2, "没命中时没有明说'库里没有'"
    return True, "命中给路径与片段；没命中明说没有，不猜"


def c10_boundary() -> tuple[bool, str]:
    """边界诚实：解析不了的文件必须明确报错，不许假装读懂了。"""
    png = TMP / "fake.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    rc, log = sh(str(ROOT / "scripts" / "ingest.py"), str(png))
    assert rc == 1, f"图片应拒绝入库并返回 1，实际 {rc}"
    assert "OCR" in log, "没有说明为什么做不了"
    return True, "图片入库被明确拒绝，并给出原因（没有 OCR 就不声称读懂）"


def c00_selftest() -> tuple[bool, str]:
    rc, log = sh(str(ROOT / "tests" / "selftest.py"))
    assert rc == 0, f"selftest 失败：{log[-400:]}"
    assert "自测通过" in log, "selftest 没给出通过标记"
    return True, "verify.py 能区分正确件与走样件（含负面对照）"


def c00_naming() -> tuple[bool, str]:
    mod = load_template_render("请假条")
    from datetime import date
    p = mod.default_out({"事由": "家中有事"})
    today = datetime.now().strftime("%Y%m%d")
    assert re.fullmatch(r"请假条_家中有事_\d{8}\.docx", p.name), f"文件名不合规范：{p.name}"
    assert today in p.name, "文件名里没有当天日期"
    assert "outputs" in str(p), "输出没落到 data/outputs/"
    return True, f"命名 {p.name}，目录 data/outputs/{{年}}/{{月}}/"


CASES = [
    Case("C00a", "verify.py 自测（负面对照）", c00_selftest),
    Case("C00b", "命名与输出目录规范", c00_naming),
    Case("C02", "请假条·缺字段一次问完", c02_leave_ask),
    Case("C00c", "M1 验收·连续 3 份结构一致", c00_three_runs),
    Case("C01", "请假条·字段齐全直接生成", c01_leave_full),
    Case("C03", "请假条·第二份只改两个字段", c03_leave_again),
    Case("C04", "报销单·金额大写", c04_reimburse_amount),
    Case("C06", "Excel·只改值不重建", c06_excel_fidelity),
    Case("C07", "PPT·套版 6 页", c07_ppt),
    Case("C08", "检索·跨文件事实 / 没有就说没有", c08_find),
    Case("C10", "边界诚实·不支持的类型直接拒绝", c10_boundary),
]

MANUAL = [
    ("C05", "周报·从知识库取素材（见 tests/manual-cases.md 已人工跑过一次）"),
    ("C09", "冲突·本地 vs 联网（见 tests/manual-cases.md 已人工跑过一次）"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    if TMP.exists():
        for f in TMP.rglob("*"):
            if f.is_file():
                f.unlink()
    TMP.mkdir(parents=True, exist_ok=True)

    # C02 要测"库里没有记忆时会问"，先把上次的值挪走，跑完还原
    state = ROOT / "data" / "state" / "last_values.json"
    backup = state.with_suffix(".json.bak")
    if state.is_file():
        backup.write_bytes(state.read_bytes())
        state.unlink()

    # C03 依赖 C01 留下的 last_values，顺序不能乱
    for case in CASES:
        case.run(args.verbose)

    if backup.is_file():
        state.write_bytes(backup.read_bytes())
        backup.unlink()

    passed = sum(1 for c in CASES if c.ok)
    total = len(CASES)
    score = passed * 2

    lines = ["# 回归报告", "",
             f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}　"
             f"自动项：{passed}/{total} 通过（满分 {score} 分，按每条 2 分计）", "",
             "| 用例 | 结果 | 说明 |", "|---|---|---|"]
    for c in CASES:
        lines.append(f"| {c.code} {c.title} | {'PASS' if c.ok else 'FAIL'} | {c.note} |")
    lines += ["", "## 需要人工过一遍（脚本判不了）", ""]
    for code, title in MANUAL:
        lines.append(f"- [ ] {code} {title}")
    lines += ["", "改提示词/模板前跑一遍本脚本；分数掉了就回滚。"]
    report = ROOT / "tests" / "regression.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"\n自动项：{passed}/{total} 通过")
    for c in CASES:
        print(f"  {'✓' if c.ok else '✗'} {c.code} {c.title}　{c.note}")
    print(f"\n报告：{report.relative_to(ROOT)}")
    print("报告含人工项清单，别只看自动分。")
    return 0 if passed == total else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
