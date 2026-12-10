"""比较原件和生成件经过 LibreOffice 渲染后的分页和关键文字。"""
from __future__ import annotations

import re
import tempfile
import unicodedata
from pathlib import Path

from office_pdf import render_pdf


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text))


def check_layout(source: Path, target: Path, expected: list[str]) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("请先运行 python -m pip install -r requirements-layout.txt。") from exc

    if source.suffix.lower() not in {".docx", ".xlsx", ".pptx"} or source.suffix.lower() != target.suffix.lower():
        raise ValueError("原件和生成件应是同一种 DOCX、XLSX 或 PPTX 格式。")
    if not source.is_file() or not target.is_file():
        raise ValueError("找不到原件或生成件。")

    with tempfile.TemporaryDirectory(prefix="workbench-layout-") as folder:
        workspace = Path(folder)
        profile = workspace / "profile"
        original = PdfReader(str(render_pdf(source, workspace / "source", profile)))
        generated = PdfReader(str(render_pdf(target, workspace / "target", profile)))
        original_count = len(original.pages)
        generated_count = len(generated.pages)
        if not original_count or not generated_count:
            raise RuntimeError("原件或生成件的 PDF 没有页面。")

        print(f"PDF 页数  原件 {original_count} 页，生成件 {generated_count} 页")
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

        if expected:
            rendered = _normalized("".join(page.extract_text() or "" for page in generated.pages))
            for index, text in enumerate(expected, 1):
                if _normalized(text) not in rendered:
                    findings.append(f"PDF 未完整提取到第 {index} 项指定文字，请检查裁切和字体。")

    return findings
