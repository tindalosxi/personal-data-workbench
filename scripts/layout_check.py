"""比较原件和生成件经过 LibreOffice 渲染后的分页和关键文字。"""
from __future__ import annotations

import re
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from office_pdf import render_pdf


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def check_layout(source: Path, target: Path, expected: list[str]) -> list[str]:
    if source.suffix.lower() not in {".docx", ".xlsx", ".pptx"} or source.suffix.lower() != target.suffix.lower():
        raise ValueError("原件和生成件应是同一种 DOCX、XLSX 或 PPTX 格式。")
    if not source.is_file() or not target.is_file():
        raise ValueError("找不到原件或生成件。")

    with tempfile.TemporaryDirectory(prefix="workbench-layout-") as folder:
        workspace = Path(folder)
        profile = workspace / "profile"
        source_pdf = render_pdf(source, workspace / "source", profile)
        target_pdf = render_pdf(target, workspace / "target", profile)
        report = compare_pdfs(source_pdf, target_pdf, expected)
        print(f"PDF 页数  原件 {report['original_pages']} 页，生成件 {report['generated_pages']} 页")
        return report["findings"]


def _positions(page):
    positions = defaultdict(list)
    for word in page.extract_words():
        key = _normalized(word["text"])
        if len(key) >= 2:
            positions[key].append((word["x0"], word["top"]))
    return positions


def _overlaps(page):
    """统计两个不同字符的文字框大面积相交的情况。"""
    active = []
    collisions = Counter()
    for char in sorted(page.chars, key=lambda item: item["top"]):
        if not char["upright"] or not char["text"].strip():
            continue
        width = char["x1"] - char["x0"]
        height = char["bottom"] - char["top"]
        if min(width, height) <= 0:
            continue
        active = [other for other in active if other["bottom"] > char["top"]]
        for other in active:
            if other["text"] == char["text"]:
                continue
            x = min(other["x1"], char["x1"]) - max(other["x0"], char["x0"])
            y = min(other["bottom"], char["bottom"]) - char["top"]
            other_area = (other["x1"] - other["x0"]) * (other["bottom"] - other["top"])
            if x > 0 and y > 0 and x * y >= 0.65 * min(width * height, other_area):
                collisions[tuple(sorted((other["text"], char["text"])))] += 1
        active.append(char)
    return collisions


def compare_pdfs(source: Path, target: Path, expected: list[str]) -> dict:
    try:
        from pypdf import PdfReader
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("请先运行 python -m pip install -r requirements-layout.txt。") from exc

    original = PdfReader(str(source))
    generated = PdfReader(str(target))
    with pdfplumber.open(source) as source_layout, pdfplumber.open(target) as target_layout:
        original_count = len(original.pages)
        generated_count = len(generated.pages)
        if not original_count or not generated_count:
            raise RuntimeError("原件或生成件的 PDF 没有页面。")

        findings = []
        if original_count != generated_count:
            findings.append("生成件的页数和原件不同。")

        resized = []
        for index, (before, after) in enumerate(zip(original.pages, generated.pages), 1):
            def page_geometry(page):
                box = page.cropbox
                return float(box.width), float(box.height), page.rotation % 360

            previous = page_geometry(before)
            current = page_geometry(after)
            if any(abs(a - b) > 0.5 for a, b in zip(previous, current)):
                resized.append(str(index))
        if resized:
            findings.append("纸张尺寸或方向变化，涉及第 " + "、".join(resized) + " 页。")

        for index, after in enumerate(target_layout.pages, 1):
            before = source_layout.pages[index - 1] if index <= original_count else None
            collisions = _overlaps(after) - (_overlaps(before) if before else Counter())
            if collisions:
                findings.append(f"第 {index} 页检查到新增文字框重叠，请对照预览。")
            if before and index not in {int(page) for page in resized}:
                prior = _positions(before)
                current = _positions(after)
                moves = [max(abs(old[0][0] - current[key][0][0]), abs(old[0][1] - current[key][0][1]))
                         for key, old in prior.items() if len(old) == len(current.get(key, [])) == 1]
                shifts = [m for m in moves if m > 4]
                if shifts:
                    findings.append(f"第 {index} 页有 {len(shifts)} 处可匹配文字发生位移，"
                                    f"最大约 {max(shifts):.0f} 磅。")

        if expected:
            rendered = _normalized("".join(page.extract_text() or "" for page in generated.pages))
            for index, text in enumerate(expected, 1):
                if _normalized(text) not in rendered:
                    findings.append(f"PDF 未完整提取到第 {index} 项指定文字，请检查裁切和字体。")

    return {"original_pages": original_count, "generated_pages": generated_count, "findings": findings}
