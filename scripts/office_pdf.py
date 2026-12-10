"""用独立 LibreOffice 配置将本地文档渲染为 PDF。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

FORMATS = {".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".odt"}


def soffice_path() -> Path | None:
    candidates = [
        os.environ.get("SOFFICE_PATH"),
        os.environ.get("DOC_FACTORY_SOFFICE"),
        shutil.which("soffice"),
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        r"~\AppData\Local\Programs\LibreOffice\program\soffice.exe",
        r"D:\LibreOffice\program\soffice.exe",
        r"D:\Program Files\LibreOffice\program\soffice.exe",
    ]
    for candidate in candidates:
        if candidate:
            executable = Path(candidate).expanduser()
            if executable.is_file():
                return executable.resolve()
    return None


def render_pdf(source: Path, destination: Path, profile: Path) -> Path:
    executable = soffice_path()
    if executable is None:
        raise RuntimeError("找不到 LibreOffice。请安装或通过 SOFFICE_PATH 指定可执行文件。")
    if source.suffix.lower() not in FORMATS:
        raise ValueError(f"不支持渲染 {source.suffix} 格式。")
    if os.name == "nt" and executable.name.lower() == "soffice.exe":
        console_executable = executable.with_suffix(".com")
        if console_executable.is_file():
            executable = console_executable
    source = source.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    pdf = destination / (source.stem + ".pdf")
    process = subprocess.run(
        [str(executable), "--headless", "--norestore", "--nofirststartwizard",
         f"-env:UserInstallation={profile.resolve().as_uri()}",
         "--convert-to", "pdf", "--outdir", str(destination.resolve()), str(source)],
        capture_output=True, encoding="utf-8", errors="replace", timeout=180,
    )
    if process.returncode or not pdf.is_file() or not pdf.stat().st_size:
        detail = (process.stderr or process.stdout).strip()[:250]
        raise RuntimeError("LibreOffice 渲染失败。" + detail)
    return pdf
