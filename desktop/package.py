#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""组装/更新桌面版运行时。

做两件事：
1. 首次：把 DSH 自带的 Electron 运行时复制到 desktop/runtime（约 300 MB）
2. 每次：把 desktop/app 里的前端与主进程文件同步到 runtime/resources/app

为什么复用 DSH 的 Electron 而不是装一套：
- 本机已有可用运行时，不额外下载、不依赖 Node/npm
- 结构一样：runtime 就是一个 Electron 目录，resources/app 换成本项目的代码

用法：
    python desktop/package.py            # 组装 + 同步
    python desktop/package.py --sync     # 只同步代码（改了界面后用）
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = HERE / "runtime"
APP = HERE / "app"


def find_electron_home() -> Path | None:
    """找一个可复用的 Electron 目录（含 DeepSeek Harness.exe 或 electron.exe）。

    优先使用显式指定的 Electron 目录，再查找本机已有的运行时。
    """
    import os
    import shutil

    cands: list[Path] = []
    for key in ("ELECTRON_HOME", "DOC_FACTORY_RUNTIME", "DSH_RUNTIME"):
        val = os.environ.get(key)
        if val:
            cands.append(Path(val))
    cands += [
        Path("D:/DSH"),
        Path("C:/DSH"),
        Path(os.path.expanduser("~/.dsh/dsh-runtime")),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DSH",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "doc-factory",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "DSH",
    ]
    for c in cands:
        if not str(c) or not str(c).strip():
            continue
        if (c / "DeepSeek Harness.exe").is_file() or (c / "electron.exe").is_file():
            return c
    return None


DSH = find_electron_home()

EXE = "DocFactoryAgent.exe"
RUNTIME_FILES = [
    "LICENSE", "LICENSES.chromium.html",
    "chrome_elf.dll", "libEGL.dll", "libGLESv2.dll",
    "resources.pak", "icudtl.dat", "v8_context_snapshot.bin", "snapshot_blob.bin",
    "d3dcompiler_47.dll", "dxcompiler.dll", "dxil.dll", "ffmpeg.dll",
    "vk_swiftshader.dll", "vulkan-1.dll", "vk_swiftshader_icd.json",
]
LOCALES = ["zh-CN.pak", "en-US.pak", "zh-TW.pak"]
APP_FILES = ["package.json", "main.js", "preload.js", "icon.png"]


def assemble() -> None:
    if DSH is None:
        print("没找到可复用的 Electron 运行时。")
        print("做法二选一：")
        print("  1) 设置环境变量 ELECTRON_HOME 指向 Electron 目录（含 electron.exe）")
        print("  2) 手动把 Electron 目录放到 desktop/runtime，再把 desktop/app 放进 resources/app")
        sys.exit(1)
    src_exe = DSH / "DeepSeek Harness.exe"
    if not src_exe.is_file():
        src_exe = DSH / "electron.exe"
    if not src_exe.is_file():
        print(f"目录里没有可执行文件：{DSH}")
        sys.exit(1)

    (RUNTIME / "resources" / "app").mkdir(parents=True, exist_ok=True)
    (RUNTIME / "locales").mkdir(parents=True, exist_ok=True)

    shutil.copy2(src_exe, RUNTIME / EXE)
    for name in RUNTIME_FILES:
        s = DSH / name
        if s.is_file():
            shutil.copy2(s, RUNTIME / name)
    for name in LOCALES:
        s = DSH / "locales" / name
        if s.is_file():
            shutil.copy2(s, RUNTIME / "locales" / name)
    print(f"运行时已就位：{RUNTIME}（{sum(p.stat().st_size for p in RUNTIME.rglob('*') if p.is_file()) / 1048576:.0f} MB）")


def sync() -> None:
    target = RUNTIME / "resources" / "app"
    target.mkdir(parents=True, exist_ok=True)
    for name in APP_FILES:
        shutil.copy2(APP / name, target / name)
    print(f"已同步 {len(APP_FILES)} 个文件 → {target}")


def _write_bat(path: Path, text: str) -> None:
    """批处理用 CRLF + GBK，避免中文在 cmd 里乱码。"""
    path.write_bytes(text.replace("\n", "\r\n").encode("gbk", errors="replace"))


INSTALL_CMD = r"""@echo off
chcp 936 >nul
setlocal
echo 正在安装「文档工厂 Agent」...
set "SRC=%~dp0DocFactoryAgent"
set "DEST=%LOCALAPPDATA%\DocFactoryAgent"
set "EXE=%DEST%\desktop\runtime\DocFactoryAgent.exe"
if not exist "%SRC%\desktop\runtime\DocFactoryAgent.exe" (
  echo 找不到程序文件：%SRC%
  pause & exit /b 1
)
tasklist /fi "imagename eq DocFactoryAgent.exe" 2>nul | find /i "DocFactoryAgent.exe" >nul
if not errorlevel 1 (
  echo 请先从托盘退出应用，再安装或更新。
  pause & exit /b 1
)
robocopy "%SRC%" "%DEST%" /E /XD data backups logs /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
  echo 复制失败，请检查磁盘空间或权限。
  pause & exit /b 1
)
echo 创建快捷方式...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d='%EXE%'; $w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\文档工厂 Agent.lnk'); $s.TargetPath=$d; $s.WorkingDirectory='%DEST%'; $s.Save(); $m=Join-Path ([Environment]::GetFolderPath('Programs')) '文档工厂 Agent.lnk'; $s2=$w.CreateShortcut($m); $s2.TargetPath=$d; $s2.WorkingDirectory='%DEST%'; $s2.Save()"
echo.
echo 安装完成：%DEST%
echo 桌面和开始菜单已创建「文档工厂 Agent」快捷方式。
if /i "%~1"=="--no-launch" exit /b 0
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%EXE%'"
pause
"""

UNINSTALL_CMD = r"""@echo off
chcp 936 >nul
setlocal
set "DEST=%LOCALAPPDATA%\DocFactoryAgent"
set "EXE=%DEST%\desktop\runtime\DocFactoryAgent.exe"
echo 正在卸载「文档工厂 Agent」...
tasklist /fi "imagename eq DocFactoryAgent.exe" 2>nul | find /i "DocFactoryAgent.exe" >nul
if not errorlevel 1 (
  echo 请先从托盘退出应用，再卸载。
  pause & exit /b 1
)
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $base=[IO.Path]::GetFullPath($env:DEST); foreach($name in @('agent','desktop','docs','scripts','seed','skills','plugins','README.md','AGENTS.md','LICENSE','requirements.txt','启动桌面版.cmd')) { $item=[IO.Path]::GetFullPath([IO.Path]::Combine($base,$name)); if ([IO.Path]::GetDirectoryName($item) -ne $base) { throw 'Invalid uninstall path' }; if (Test-Path -LiteralPath $item) { Remove-Item -LiteralPath $item -Recurse -Force } }"
if errorlevel 1 (
  echo 无法移除部分程序文件，请关闭占用程序后重试。
  pause & exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Remove-Item ([Environment]::GetFolderPath('Desktop')+'\文档工厂 Agent.lnk') -Force -ErrorAction SilentlyContinue; Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) '文档工厂 Agent.lnk') -Force -ErrorAction SilentlyContinue"
echo 已删除程序文件，原数据保留在 %DEST%\data。
if /i "%~1"=="--no-pause" exit /b 0
pause
"""

README_TXT = """文档工厂 Agent · 安装说明

1. 整个文件夹可以放在任意位置（U 盘也行），双击「安装.cmd」安装到本机：
   %LOCALAPPDATA%\\DocFactoryAgent，并创建桌面 / 开始菜单快捷方式。
2. 不想安装：直接双击 DocFactoryAgent\\启动桌面版.cmd 也能用（绿色版）。
3. 更新或卸载前先从托盘退出应用。双击「安装.cmd」可覆盖更新程序。
   双击「卸载.cmd」移除程序和快捷方式，保留数据及备份。
4. 数据（模板、知识库、产出物、模型 key）都在 DocFactoryAgent\\data 下。

要求：Windows 10/11。请先安装 Python，并在程序目录运行
python -m pip install -r requirements.txt 安装文档依赖。
如果 Python 不在 PATH 中，可通过 DOC_FACTORY_PYTHON 指定其路径。
"""


def dist(with_zip: bool = False) -> None:
    """做一个可分发目录：程序 + 数据骨架 + 安装/卸载脚本。"""
    out = HERE / "dist"
    stage = out / "DocFactoryAgent"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    print("复制运行时…", flush=True)
    shutil.copytree(RUNTIME, stage / "desktop" / "runtime",
                    ignore=shutil.ignore_patterns("debug.log", "*.log"))

    print("复制程序与数据…", flush=True)
    for name in ("agent", "scripts", "seed", "skills", "plugins", "docs"):
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, stage / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("README.md", "AGENTS.md", "LICENSE", "requirements.txt",
                 "requirements-layout.txt", "启动桌面版.cmd"):
        src = ROOT / name
        if src.is_file():
            shutil.copy2(src, stage / name)

    _write_bat(out / "安装.cmd", INSTALL_CMD)
    _write_bat(out / "卸载.cmd", UNINSTALL_CMD)
    (out / "说明.txt").write_text(README_TXT, encoding="utf-8")

    size = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) / 1048576
    print(f"分发目录已生成：{stage}（{size:.0f} MB）", flush=True)

    if with_zip:
        print("打包 zip（可能要一两分钟）…", flush=True)
        archive = shutil.make_archive(str(out / "DocFactoryAgent-portable"), "zip", str(out), "DocFactoryAgent")
        print(f"zip：{archive}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true", help="只同步代码，不重建运行时")
    ap.add_argument("--dist", action="store_true", help="生成可分发目录（含安装/卸载脚本）")
    ap.add_argument("--zip", action="store_true", help="配合 --dist，同时打 zip")
    args = ap.parse_args()

    if not args.sync or args.dist:
        if (RUNTIME / EXE).is_file():
            print("运行时已存在，跳过复制（要重建先删掉 desktop/runtime）")
        else:
            assemble()
    sync()
    if args.dist:
        dist(with_zip=args.zip)
    print("完成。双击 启动桌面版.cmd 打开窗口。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
