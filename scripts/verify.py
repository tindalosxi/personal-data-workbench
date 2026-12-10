#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档一致性校验器 —— 把"自检"从提示词变成断言。

零第三方依赖：只用 zipfile + ElementTree，所以换任何环境都能跑。

用法
----
    python verify.py snapshot <模板文件> <基线.json>
    python verify.py check    <基线.json> <生成文件> [--allow-row-change] [--strict]

退出码
------
    0 = 全部通过（可能有 WARN）
    1 = 有 FAIL
    2 = 用法 / 文件错误

设计说明
--------
snapshot 从**模板原件**自动抽出一份结构指纹（字体集合、页边距、表格骨架、
合并单元格、冻结窗格、占位符位置…），存成 JSON。
check 拿生成件去比这份指纹：多出来的东西 = 走样，少掉的东西 = 丢失。

不硬编码任何格式约定，基线完全从模板学来 —— 换模板不用改脚本。
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

# ---------------------------------------------------------------- 常量

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

# 生成件里绝不该出现的占位痕迹
PLACEHOLDER_PATTERNS = [
    (r"\{\{[^{}]{1,40}\}\}", "双花括号占位符"),
    (r"<<[^<>]{1,40}>>", "双尖括号占位符"),
    (r"【\s*待填\s*】", "待填标记"),
    (r"\[\s*待填\s*\]", "待填标记"),
    (r"XXX+", "占位 X"),
]

XL_ERRORS = ("#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#N/A", "#NULL!", "#NUM!")


# ---------------------------------------------------------------- 输出

class Report:
    def __init__(self) -> None:
        self.items: list[tuple[str, str, str]] = []  # (level, title, detail)

    def ok(self, title: str, detail: str = "") -> None:
        self.items.append(("PASS", title, detail))

    def warn(self, title: str, detail: str = "") -> None:
        self.items.append(("WARN", title, detail))

    def fail(self, title: str, detail: str = "") -> None:
        self.items.append(("FAIL", title, detail))

    @property
    def failed(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "FAIL")

    @property
    def warned(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "WARN")

    def render(self) -> str:
        icon = {"PASS": "[PASS]", "WARN": "[WARN]", "FAIL": "[FAIL]"}
        lines = []
        for level, title, detail in self.items:
            head = f"{icon[level]} {title}"
            lines.append(head if not detail else f"{head}\n       {detail}")
        tail = (
            f"\n{'=' * 60}\n"
            f"通过 {sum(1 for lv, _, _ in self.items if lv == 'PASS')} | "
            f"警告 {self.warned} | 失败 {self.failed}"
        )
        if self.failed:
            tail += "\n结论：不通过。修完上面的 FAIL 再交付。"
        elif self.warned:
            tail += "\n结论：通过，但有警告项，交付时向用户说明。"
        else:
            tail += "\n结论：通过。"
        return "\n".join(lines) + tail


# ---------------------------------------------------------------- 工具

def read_xml(zf: zipfile.ZipFile, name: str):
    try:
        return __import__("xml.etree.ElementTree", fromlist=["ElementTree"]).fromstring(
            zf.read(name)
        )
    except KeyError:
        return None
    except Exception as exc:  # 损坏的 XML
        print(f"! 无法解析 {name}: {exc}", file=sys.stderr)
        return None


def collect_text(root, tag: str) -> str:
    return "".join(el.text or "" for el in root.iter(tag))


def q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def twips_to_cm(v: str | None) -> float | None:
    if not v:
        return None
    return round(int(v) / 1440 * 2.54, 2)


def emu_to_cm(v: str | None) -> float | None:
    if not v:
        return None
    return round(int(v) / 360000, 2)


# ---------------------------------------------------------------- Word

def snapshot_docx(path: Path) -> dict:
    with zipfile.ZipFile(path) as zf:
        doc = read_xml(zf, "word/document.xml")
        if doc is None:
            raise ValueError("不是有效的 docx：缺 word/document.xml")

        fonts, sizes = set(), set()
        for rpr in doc.iter(q(W, "rPr")):
            rf = rpr.find(q(W, "rFonts"))
            if rf is not None:
                for attr in ("ascii", "eastAsia", "hAnsi"):
                    v = rf.get(q(W, attr))
                    if v:
                        fonts.add(v)
            sz = rpr.find(q(W, "sz"))
            if sz is not None and sz.get(q(W, "val")):
                sizes.add(sz.get(q(W, "val")))

        margins = {}
        sect = doc.find(f".//{q(W, 'sectPr')}")
        if sect is not None:
            pg = sect.find(q(W, "pgMar"))
            if pg is not None:
                for side in ("top", "right", "bottom", "left"):
                    margins[side] = twips_to_cm(pg.get(q(W, side)))
            pg_sz = sect.find(q(W, "pgSz"))
            if pg_sz is not None:
                margins["paper_w"] = twips_to_cm(pg_sz.get(q(W, "w")))
                margins["paper_h"] = twips_to_cm(pg_sz.get(q(W, "h")))
                margins["orientation"] = pg_sz.get(q(W, "orient")) or "portrait"

        tables = []
        for tbl in doc.iter(q(W, "tbl")):
            grid = tbl.find(q(W, "tblGrid"))
            cols = len(list(grid)) if grid is not None else 0
            rows = len(list(tbl.findall(q(W, "tr"))))
            tables.append({"rows": rows, "cols": cols})

        hf_text = []
        for name in ("header1.xml", "header2.xml", "header3.xml",
                     "footer1.xml", "footer2.xml", "footer3.xml"):
            node = read_xml(zf, f"word/{name}")
            if node is not None:
                txt = collect_text(node, q(W, "t")).strip()
                if txt:
                    hf_text.append(txt)

        body_text = collect_text(doc, q(W, "t"))

        # 段落样式分布（判断是否整体串了样式）
        pstyles = sorted({el.get(q(W, "val")) or "" for el in doc.iter(q(W, "pStyle"))})

        return {
            "type": "docx",
            "source": path.name,
            "fonts": sorted(fonts),
            "sizes": sorted(sizes),
            "margins": margins,
            "tables": tables,
            "header_footer": hf_text,
            "paragraph_styles": pstyles,
            "text_length": len(body_text),
            "forbidden": [],
        }


def check_docx(baseline: dict, path: Path, rep: Report, allow_row_change: bool) -> None:
    with zipfile.ZipFile(path) as zf:
        doc = read_xml(zf, "word/document.xml")
        if doc is None:
            rep.fail("文件结构", "缺 word/document.xml，不是有效 docx")
            return

        # 1. 占位符残留
        text = collect_text(doc, q(W, "t"))
        hits = []
        for pat, label in PLACEHOLDER_PATTERNS:
            for m in re.finditer(pat, text):
                hits.append(f"{label}: {m.group(0)[:30]}")
        if hits:
            rep.fail("占位符残留", "发现 %d 处：\n       %s" % (len(hits), "\n       ".join(hits[:8])))
        else:
            rep.ok("占位符残留", "无 {{}} / <<>> / 待填 痕迹")

        # 2. forbidden 自定义禁用词（来自基线手工添加）
        forb = [w for w in baseline.get("forbidden", []) if w and w in text]
        if forb:
            rep.fail("禁用词残留", "生成件仍包含：%s" % "、".join(forb))

        # 3. 字体：生成件不得引入模板没有的字体
        g_fonts, g_sizes = set(), set()
        for rpr in doc.iter(q(W, "rPr")):
            rf = rpr.find(q(W, "rFonts"))
            if rf is not None:
                for attr in ("ascii", "eastAsia", "hAnsi"):
                    v = rf.get(q(W, attr))
                    if v:
                        g_fonts.add(v)
            sz = rpr.find(q(W, "sz"))
            if sz is not None and sz.get(q(W, "val")):
                g_sizes.add(sz.get(q(W, "val")))

        t_fonts = set(baseline.get("fonts", []))
        extra = sorted(g_fonts - t_fonts)
        if extra:
            rep.fail("字体一致性", "生成件引入模板没有的字体：%s（模板：%s）"
                     % ("、".join(extra), "、".join(sorted(t_fonts)) or "无"))
        else:
            rep.ok("字体一致性", "未引入新字体")

        t_sizes = set(baseline.get("sizes", []))
        extra_sz = sorted(g_sizes - t_sizes)
        if extra_sz:
            rep.warn("字号一致性", "出现模板没有的字号（半磅）：%s" % "、".join(extra_sz))

        # 4. 页边距
        g_margins = {}
        sect = doc.find(f".//{q(W, 'sectPr')}")
        if sect is not None:
            pg = sect.find(q(W, "pgMar"))
            if pg is not None:
                for side in ("top", "right", "bottom", "left"):
                    g_margins[side] = twips_to_cm(pg.get(q(W, side)))
            pg_sz = sect.find(q(W, "pgSz"))
            if pg_sz is not None:
                g_margins["paper_w"] = twips_to_cm(pg_sz.get(q(W, "w")))
                g_margins["paper_h"] = twips_to_cm(pg_sz.get(q(W, "h")))
                g_margins["orientation"] = pg_sz.get(q(W, "orient")) or "portrait"

        t_margins = baseline.get("margins", {})
        diff = {k: (t_margins.get(k), g_margins.get(k))
                for k in t_margins if t_margins.get(k) != g_margins.get(k)}
        if diff:
            detail = "；".join(f"{k}: 模板 {v[0]} → 生成 {v[1]}" for k, v in diff.items())
            rep.fail("页面设置", detail)
        else:
            rep.ok("页面设置", "页边距、纸张、方向一致")

        # 5. 表格骨架
        g_tables = []
        for tbl in doc.iter(q(W, "tbl")):
            grid = tbl.find(q(W, "tblGrid"))
            g_tables.append({
                "rows": len(list(tbl.findall(q(W, "tr")))),
                "cols": len(list(grid)) if grid is not None else 0,
            })
        t_tables = baseline.get("tables", [])
        if len(g_tables) != len(t_tables):
            rep.fail("表格数量", f"模板 {len(t_tables)} 个，生成 {len(g_tables)} 个")
        else:
            bad = []
            for i, (t, g) in enumerate(zip(t_tables, g_tables), 1):
                if t["cols"] != g["cols"]:
                    bad.append(f"第{i}个：列数 模板 {t['cols']} → 生成 {g['cols']}")
                elif t["rows"] != g["rows"]:
                    lv = "允许" if allow_row_change else "变更"
                    bad.append(f"第{i}个：行数 模板 {t['rows']} → 生成 {g['rows']}（{lv}）")
            hard = [b for b in bad if "列数" in b]
            soft = [b for b in bad if "列数" not in b]
            if hard:
                rep.fail("表格骨架", "\n       ".join(hard))
            elif soft and not allow_row_change:
                rep.fail("表格骨架", "\n       ".join(soft))
            else:
                rep.ok("表格骨架", f"{len(g_tables)} 个表格，列数/行数一致")

        # 6. 页眉页脚
        g_hf = []
        for name in ("header1.xml", "header2.xml", "header3.xml",
                     "footer1.xml", "footer2.xml", "footer3.xml"):
            node = read_xml(zf, f"word/{name}")
            if node is not None:
                txt = collect_text(node, q(W, "t")).strip()
                if txt:
                    g_hf.append(txt)
        t_hf = baseline.get("header_footer", [])
        if t_hf:
            missing = [x for x in t_hf if x not in g_hf]
            if missing:
                rep.warn("页眉页脚", "以下内容在生成件里不见了：%s" % "、".join(missing[:3]))
            else:
                rep.ok("页眉页脚", "保留完整")
        else:
            rep.ok("页眉页脚", "模板无页眉页脚，跳过")

        # 7. 段落样式
        g_styles = {el.get(q(W, "val")) or "" for el in doc.iter(q(W, "pStyle"))}
        t_styles = set(baseline.get("paragraph_styles", []))
        extra_st = sorted(g_styles - t_styles)
        if extra_st:
            rep.warn("段落样式", "出现模板没有的样式：%s" % "、".join(extra_st))
        else:
            rep.ok("段落样式", "样式集合未越界")


# ---------------------------------------------------------------- Excel

def _sheet_targets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """返回 [(sheet 名, zip 内路径)]，按工作簿顺序。"""
    wb = read_xml(zf, "xl/workbook.xml")
    rels = read_xml(zf, "xl/_rels/workbook.xml.rels")
    if wb is None or rels is None:
        return []
    rid_map = {}
    for rel in rels:
        rid_map[rel.get("Id")] = rel.get("Target", "")
    out = []
    r_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    for sh in wb.iter(q(S, "sheet")):
        name = sh.get("name") or ""
        rid = sh.get(f"{{{r_ns}}}id")
        target = rid_map.get(rid, "")
        if target.startswith("/"):
            target = target.lstrip("/")
        elif not target.startswith("xl/"):
            target = "xl/" + target
        out.append((name, target))
    return out


def snapshot_xlsx(path: Path) -> dict:
    with zipfile.ZipFile(path) as zf:
        sheets = []
        for name, target in _sheet_targets(zf):
            root = read_xml(zf, target)
            if root is None:
                continue
            merges = sorted({mc.get("ref", "") for mc in root.iter(q(S, "mergeCell"))})
            cols = []
            for col in root.iter(q(S, "col")):
                cols.append({
                    "min": col.get("min"),
                    "max": col.get("max"),
                    "width": col.get("width"),
                    "hidden": col.get("hidden") == "1",
                })
            freeze = None
            pane = root.find(f".//{q(S, 'pane')}")
            if pane is not None:
                freeze = {"xSplit": pane.get("xSplit"), "ySplit": pane.get("ySplit"),
                          "topLeftCell": pane.get("topLeftCell"), "state": pane.get("state")}
            sheets.append({"name": name, "merges": merges, "cols": cols, "freeze": freeze})
        return {"type": "xlsx", "source": path.name, "sheets": sheets, "forbidden": []}


def check_xlsx(baseline: dict, path: Path, rep: Report, allow_row_change: bool) -> None:
    with zipfile.ZipFile(path) as zf:
        t_sheets = baseline.get("sheets", [])
        g_sheets = []
        for name, target in _sheet_targets(zf):
            root = read_xml(zf, target)
            if root is None:
                continue
            merges = sorted({mc.get("ref", "") for mc in root.iter(q(S, "mergeCell"))})
            cols = []
            for col in root.iter(q(S, "col")):
                cols.append({"min": col.get("min"), "max": col.get("max"),
                             "width": col.get("width"), "hidden": col.get("hidden") == "1"})
            freeze = None
            pane = root.find(f".//{q(S, 'pane')}")
            if pane is not None:
                freeze = {"xSplit": pane.get("xSplit"), "ySplit": pane.get("ySplit"),
                          "topLeftCell": pane.get("topLeftCell"), "state": pane.get("state")}
            g_sheets.append({"name": name, "merges": merges, "cols": cols, "freeze": freeze, "root": root})

        # 1. 工作表名单
        t_names = [s["name"] for s in t_sheets]
        g_names = [s["name"] for s in g_sheets]
        if t_names != g_names:
            rep.fail("工作表", f"模板 {t_names} → 生成 {g_names}")
        else:
            rep.ok("工作表", "%d 个，名称顺序一致" % len(g_names))

        # 2. 逐表比对
        by_name = {s["name"]: s for s in g_sheets}
        residue: list[str] = []
        sheet_text: list[str] = []
        for ts in t_sheets:
            gs = by_name.get(ts["name"])
            if gs is None:
                continue
            # 合并单元格
            if set(ts["merges"]) != set(gs["merges"]):
                miss = sorted(set(ts["merges"]) - set(gs["merges"]))
                add = sorted(set(gs["merges"]) - set(ts["merges"]))
                rep.fail(f"合并单元格[{ts['name']}]",
                         f"丢失 {miss[:5]}；新增 {add[:5]}")
            else:
                rep.ok(f"合并单元格[{ts['name']}]", f"{len(ts['merges'])} 处一致")

            # 列宽
            if ts["cols"] != gs["cols"]:
                rep.warn(f"列宽[{ts['name']}]", "列宽/隐藏设置与模板不同")
            else:
                rep.ok(f"列宽[{ts['name']}]", "一致")

            # 冻结窗格
            if ts["freeze"] != gs["freeze"]:
                rep.fail(f"冻结窗格[{ts['name']}]",
                         f"模板 {ts['freeze']} → 生成 {gs['freeze']}")
            else:
                rep.ok(f"冻结窗格[{ts['name']}]", "一致" if ts["freeze"] else "均无")

            # 错误值
            errs = [v.text for v in gs["root"].iter(q(S, "v"))
                    if v.text and v.text.strip() in XL_ERRORS]
            if errs:
                rep.fail(f"公式错误[{ts['name']}]", "存在错误值：%s" % "、".join(sorted(set(errs))))
            else:
                rep.ok(f"公式错误[{ts['name']}]", "无 #REF! 类错误值")

            # 占位符残留（内联字符串）
            raw = collect_text(gs["root"], q(S, "t"))
            sheet_text.append(raw)
            for pat, label in PLACEHOLDER_PATTERNS:
                for m in re.finditer(pat, raw):
                    residue.append(f"{label}: {m.group(0)[:30]}")

        # 3. 共享字符串里的占位符
        sst = read_xml(zf, "xl/sharedStrings.xml")
        sst_text = ""
        if sst is not None:
            sst_text = collect_text(sst, q(S, "t"))
            for pat, label in PLACEHOLDER_PATTERNS:
                for m in re.finditer(pat, sst_text):
                    residue.append(f"{label}[共享字符串]: {m.group(0)[:30]}")

        if residue:
            rep.fail("占位符残留", "\n       ".join(residue[:8]))
        else:
            rep.ok("占位符残留", "工作表与共享字符串均无 {{}} / 待填 痕迹")

        # 4. 禁用词（模板里的示例人名/部门）
        text_all = "\n".join(sheet_text) + "\n" + sst_text
        forb = [w for w in baseline.get("forbidden", []) if w and w in text_all]
        if forb:
            rep.fail("禁用词残留", "生成件仍包含：%s" % "、".join(forb))
        else:
            rep.ok("禁用词残留", "无模板示例数据残留")


# ---------------------------------------------------------------- PPT

def _slide_names(zf: zipfile.ZipFile) -> list[str]:
    """按页码数字排序。

    不能直接 sorted(字符串) —— 那样 slide10.xml 会排在 slide2.xml 前面，
    10 页以上的 PPT 会整体错位比对。
    """
    names = [n for n in zf.namelist()
             if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    return sorted(names, key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))


def snapshot_pptx(path: Path) -> dict:
    with zipfile.ZipFile(path) as zf:
        slides = _slide_names(zf)
        out = []
        for name in slides:
            root = read_xml(zf, name)
            if root is None:
                continue
            phs = []
            for sp in root.iter(q(P, "sp")):
                ph = sp.find(f".//{q(P, 'ph')}")
                if ph is None:
                    continue
                xfrm = sp.find(f".//{q(A, 'xfrm')}")
                pos = None
                if xfrm is not None:
                    off = xfrm.find(q(A, "off"))
                    ext = xfrm.find(q(A, "ext"))
                    if off is not None and ext is not None:
                        pos = {
                            "x": emu_to_cm(off.get("x")), "y": emu_to_cm(off.get("y")),
                            "w": emu_to_cm(ext.get("cx")), "h": emu_to_cm(ext.get("cy")),
                        }
                phs.append({
                    "idx": ph.get("idx"),
                    "type": ph.get("type") or "body",
                    "pos": pos,
                })
            out.append({"slide": name, "placeholders": phs})
        return {"type": "pptx", "source": path.name, "slides": out, "forbidden": []}


def check_pptx(baseline: dict, path: Path, rep: Report, allow_row_change: bool) -> None:
    with zipfile.ZipFile(path) as zf:
        slides = _slide_names(zf)
        t_slides = baseline.get("slides", [])
        all_text: list[str] = []
        if len(slides) != len(t_slides):
            rep.fail("幻灯片数量", f"模板 {len(t_slides)} → 生成 {len(slides)}")
        else:
            rep.ok("幻灯片数量", f"{len(slides)} 页一致")

        for i, (t, name) in enumerate(zip(t_slides, slides), 1):
            root = read_xml(zf, name)
            if root is None:
                continue
            # 位置漂移
            drift = []
            for sp in root.iter(q(P, "sp")):
                ph = sp.find(f".//{q(P, 'ph')}")
                if ph is None:
                    continue
                target = next((x for x in t["placeholders"]
                               if x["idx"] == ph.get("idx")
                               and x["type"] == (ph.get("type") or "body")), None)
                if target is None or target["pos"] is None:
                    continue
                xfrm = sp.find(f".//{q(A, 'xfrm')}")
                if xfrm is None:
                    continue
                off, ext = xfrm.find(q(A, "off")), xfrm.find(q(A, "ext"))
                if off is None or ext is None:
                    continue
                now = {"x": emu_to_cm(off.get("x")), "y": emu_to_cm(off.get("y")),
                       "w": emu_to_cm(ext.get("cx")), "h": emu_to_cm(ext.get("cy"))}
                if now != target["pos"]:
                    drift.append(f"idx={ph.get('idx')}: {target['pos']} → {now}")

            if drift:
                rep.fail(f"占位符位置[第{i}页]", "\n       ".join(drift[:4]))
            else:
                rep.ok(f"占位符位置[第{i}页]", "未漂移")

            # 占位符是否都填了
            empty = []
            for sp in root.iter(q(P, "sp")):
                ph = sp.find(f".//{q(P, 'ph')}")
                if ph is None:
                    continue
                txt = collect_text(sp, q(A, "t")).strip()
                if not txt:
                    empty.append(f"idx={ph.get('idx')} type={ph.get('type') or 'body'}")
            if empty:
                rep.warn(f"空占位符[第{i}页]", "、".join(empty))
            else:
                rep.ok(f"空占位符[第{i}页]", "无")

            # 占位符残留
            raw = collect_text(root, q(A, "t"))
            all_text.append(raw)
            hits = []
            for pat, label in PLACEHOLDER_PATTERNS:
                for m in re.finditer(pat, raw):
                    hits.append(f"{label}: {m.group(0)[:30]}")
            if hits:
                rep.fail(f"占位符残留[第{i}页]", "\n       ".join(hits[:6]))

        # 禁用词（模板里的示例人名/部门）
        forb = [w for w in baseline.get("forbidden", [])
                if w and w in "\n".join(all_text)]
        if forb:
            rep.fail("禁用词残留", "生成件仍包含：%s" % "、".join(forb))
        else:
            rep.ok("禁用词残留", "无模板示例数据残留")


# ---------------------------------------------------------------- 入口

SNAPSHOT_FN = {
    ".docx": snapshot_docx,
    ".xlsx": snapshot_xlsx,
    ".pptx": snapshot_pptx,
}

CHECK_FN = {
    ".docx": check_docx,
    ".xlsx": check_xlsx,
    ".pptx": check_pptx,
}


def usage(msg: str = "") -> int:
    if msg:
        print(f"错误：{msg}\n", file=sys.stderr)
    print(__doc__)
    return 2


def cmd_snapshot(tpl: str, out: str) -> int:
    path = Path(tpl)
    if not path.is_file():
        return usage(f"模板不存在：{path}")
    ext = path.suffix.lower()
    if ext in (".doc", ".xls", ".ppt"):
        return usage(f"{ext} 是旧格式，请另存为 {ext}x 再编译")
    if ext == ".pdf":
        return usage("PDF 无法直接做结构指纹。请用生成 PDF 的源文件（docx/pptx）做基线。")
    fn = SNAPSHOT_FN.get(ext)
    if fn is None:
        return usage(f"不支持的类型：{ext}（支持 docx / xlsx / pptx）")
    baseline = fn(path)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(baseline, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成基线：{out_path}")
    print(f"  类型 {baseline['type']}，来源 {baseline['source']}")
    if baseline["type"] == "docx":
        print(f"  字体 {len(baseline['fonts'])} 种，表格 {len(baseline['tables'])} 个")
    elif baseline["type"] == "xlsx":
        print(f"  工作表 {len(baseline['sheets'])} 个")
    elif baseline["type"] == "pptx":
        print(f"  幻灯片 {len(baseline['slides'])} 页")
    print("  提示：可手工往 JSON 的 forbidden 数组里加禁用词（如模板里的示例人名）")
    return 0


def cmd_check(baseline_path: str, target: str, allow_row_change: bool, strict: bool) -> int:
    bp = Path(baseline_path)
    if not bp.is_file():
        return usage(f"基线不存在：{bp}（先跑 snapshot）")
    baseline = json.loads(bp.read_text(encoding="utf-8"))
    path = Path(target)
    if not path.is_file():
        return usage(f"待检文件不存在：{path}")

    ext = path.suffix.lower()
    fn = CHECK_FN.get(ext)
    if fn is None:
        return usage(f"不支持的类型：{ext}")

    rep = Report()
    fn(baseline, path, rep, allow_row_change)

    if strict:
        rep.items = [("FAIL" if lv == "WARN" else lv, t, d) for lv, t, d in rep.items]

    print(f"基线：{bp.name}（来自 {baseline.get('source', '?')}）")
    print(f"待检：{path.name}")
    print("=" * 60)
    print(rep.render())
    return 1 if rep.failed else 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return usage()
    cmd = argv[1]
    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0

    flags = {a for a in argv if a.startswith("--")}
    args = [a for a in argv[2:] if not a.startswith("--")]

    if cmd == "snapshot":
        if len(args) != 2:
            return usage("用法：verify.py snapshot <模板文件> <基线.json>")
        return cmd_snapshot(args[0], args[1])

    if cmd == "check":
        if len(args) != 2:
            return usage("用法：verify.py check <基线.json> <生成文件>")
        return cmd_check(args[0], args[1],
                         "--allow-row-change" in flags,
                         "--strict" in flags)

    return usage(f"未知命令：{cmd}")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv))
