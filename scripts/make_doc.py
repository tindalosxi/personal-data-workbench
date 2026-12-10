#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令：规则 → 文档（可选：带真实页码的目录）。

  python scripts/make_doc.py --rules docs/写作规范示例.md --out x.docx
  python scripts/make_doc.py --json spec.json --out x.docx
  python scripts/make_doc.py --rules 规范.md --dry-run        # 只看解析结果
  python scripts/make_doc.py --rules 规范.md --out x.docx --no-page-toc

目录页码怎么来的：
  先按规则排一遍 → 用 LibreOffice 转 PDF → 量出每个标题落在第几页 →
  把页码写回目录再排一遍。这样目录在任何阅读器里都能直接看到页码，
  不依赖"打开 Word 按 F9"。
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import docbuild  # noqa: E402
import spec_parse  # noqa: E402

def _soffice_candidates() -> list[Path]:
    """环境变量 → 常见安装位置 → PATH，找 LibreOffice。"""
    import os
    import shutil

    out: list[Path] = []
    for key in ("SOFFICE_PATH", "DOC_FACTORY_SOFFICE"):
        val = os.environ.get(key)
        if val:
            out.append(Path(val))
    out += [
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path(os.path.expanduser(r"~\AppData\Local\Programs\LibreOffice\program\soffice.exe")),
        Path(r"D:\LibreOffice\program\soffice.exe"),
        Path(r"D:\Program Files\LibreOffice\program\soffice.exe"),
    ]
    found = shutil.which("soffice") or shutil.which("soffice.exe")
    if found:
        out.append(Path(found))
    return out


SOFFICE = _soffice_candidates()


def find_soffice() -> Path | None:
    for p in SOFFICE:
        if p.is_file():
            return p
    return None


def to_pdf(docx: Path, outdir: Path) -> Path:
    exe = find_soffice()
    if exe is None:
        raise RuntimeError("没装 LibreOffice")
    profile = (ROOT / "data" / "agent" / "lo-profile").as_uri()
    subprocess.run([str(exe), "--headless", "--norestore", "--nofirststartwizard",
                    f"-env:UserInstallation={profile}",
                    "--convert-to", "pdf", "--outdir", str(outdir), str(docx)],
                   capture_output=True, text=True, timeout=180, check=False)
    made = sorted(outdir.glob("*.pdf"))
    if not made:
        raise RuntimeError("PDF 转换没产出文件")
    return made[0]


def measure(headings: list[str], pdf: Path) -> list[int]:
    import pymupdf

    doc = pymupdf.open(str(pdf))
    texts = [re.sub(r"\s+", "", page.get_text()) for page in doc]
    pages = []
    for h in headings:
        key = re.sub(r"\s+", "", h)
        page_no = 0
        for i, t in enumerate(texts, 1):
            if key and key in t:
                page_no = i
                break
        pages.append(page_no)
    return pages


def with_page_toc(spec: dict, out: Path) -> dict:
    """两遍排版：量页码 → 写进目录 → 重排。"""
    if not (spec.get("toc") or {}).get("enabled") or find_soffice() is None:
        return spec
    levels = int((spec.get("toc") or {}).get("levels", 3))
    headings = [b.get("text", "") for b in spec.get("blocks", [])
                if b.get("type") == "heading" and int(b.get("level", 1)) <= levels]
    if not headings:
        return spec

    tmp = Path(tempfile.mkdtemp(prefix="doctoc-"))
    try:
        first = tmp / "pass1.docx"
        docbuild.build_docx(spec, first)
        pdf = to_pdf(first, tmp)
        pages = measure(headings, pdf)

        spec2 = copy.deepcopy(spec)
        spec2["toc"]["entries"] = [{"text": h, "page": p} for h, p in zip(headings, pages)]
        docbuild.build_docx(spec2, out)

        # 第二遍校验：目录本身可能让内容移位，差一页就再修一次
        second_pdf = to_pdf(out, tmp)
        pages2 = measure(headings, second_pdf)
        if pages2 != pages:
            spec2["toc"]["entries"] = [{"text": h, "page": p}
                                       for h, p in zip(headings, pages2)]
            docbuild.build_docx(spec2, out)
        return spec2
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="按写作规范生成 docx")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--rules", help="规则文件（.md/.txt/.docx）")
    src.add_argument("--json", help="已经是结构化 spec 的 JSON")
    ap.add_argument("--out", help="输出文件")
    ap.add_argument("--dry-run", action="store_true", help="只解析，不生成")
    ap.add_argument("--report", help="把解析报告写到这个 JSON 文件")
    ap.add_argument("--no-page-toc", action="store_true",
                    help="目录用 Word 域（打开时 F9 更新），不预先算页码")
    args = ap.parse_args()

    if args.json:
        spec = json.loads(Path(args.json).read_text(encoding="utf-8"))
        report = {"matched": [], "unknown": [], "images": 0,
                  "blocks": len(spec.get("blocks", []))}
    else:
        text = spec_parse.load_rules_file(Path(args.rules))
        parsed = spec_parse.parse_rules(text)
        spec, report = parsed["spec"], parsed["report"]

    print(f"识别到 {len(report['matched'])} 条规则：")
    for item in report["matched"]:
        print(f"  ✓ {item}")
    if report.get("unknown"):
        print("没识别（请手工确认）：")
        for item in report["unknown"]:
            print(f"  ? {item}")
    print(f"正文块：{report.get('blocks', 0)}　插图：{report.get('images', 0)}")

    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    if args.dry_run:
        print(json.dumps(docbuild.normalize_spec(spec), ensure_ascii=False, indent=2)[:4000])
        return 0

    fmt = str(spec.get("format") or "docx")
    out = Path(args.out) if args.out else None
    if out is None:
        from datetime import datetime
        out = ROOT / "data" / "outputs" / f"{datetime.now():%Y}" / f"{datetime.now():%m}" / \
              f"规则生成_{datetime.now():%Y%m%d_%H%M%S}.{fmt}"
    out.parent.mkdir(parents=True, exist_ok=True)

    try:
        if fmt != "docx" or args.no_page_toc:
            out = docbuild.build(spec, out)
        else:
            try:
                spec = with_page_toc(spec, out)
            except Exception as exc:
                print(f"（页码目录没算成，退回 Word 目录域：{exc}）")
                docbuild.build_docx(spec, out)
            # with_page_toc 在没有标题时直接返回、不落盘，这里兜底真正生成一次
            if not Path(out).is_file():
                docbuild.build_docx(spec, out)
    except ValueError as exc:
        # 内容不满足目标格式（例如 Excel 没表格、PPT 没分页），给一句人话就退出
        print(f"生成失败：{exc}")
        return 2
    print(f"已生成：{out}")
    if (spec.get("toc") or {}).get("entries"):
        print(f"目录已写页码：{len(spec['toc']['entries'])} 条")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
