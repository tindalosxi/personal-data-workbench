#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""备份数据中枢。

把 data/ 压成带时间戳的 zip 放到 backups/，只保留最近 N 份。
outputs/ 和 inbox/ 不进备份（体积大、可重建）。

注意：secrets.md 会一起打包，所以 backups/ 不要同步到公开网盘。

用法：
    python scripts/backup.py
    python scripts/backup.py --retain 14
"""

from __future__ import annotations

import argparse
import datetime
import json
import secrets
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DEST = ROOT / "backups"
EXCLUDE_TOP = {"outputs", "inbox"}
EXCLUDE_FILES = {"data/agent/config.json"}  # 里面有 API key，不进备份包
EXCLUDE_PREFIX = {"data/agent/desktop-profile"}  # Electron 缓存目录，运行中会被锁住
MANIFEST = DEST / ".manifest.json"


def includes_member(name: str) -> bool:
    """备份和恢复共用同一份数据范围。"""
    rel = PurePosixPath(name.lower())
    return (len(rel.parts) >= 2 and rel.parts[0] == "data"
            and ".." not in rel.parts and "\\" not in name and ":" not in name
            and rel.parts[1] not in EXCLUDE_TOP and rel.as_posix() not in EXCLUDE_FILES
            and not any(rel.as_posix().startswith(p) for p in EXCLUDE_PREFIX))


def collect() -> list[tuple[Path, str]]:
    items = []
    for item in sorted(DATA.rglob("*")):
        if not item.is_file() or DATA.resolve() not in item.resolve().parents:
            continue
        rel = item.relative_to(ROOT).as_posix()
        if includes_member(rel):
            items.append((item, rel))
    return items


def digest(items: list[tuple[Path, str]]) -> str:
    import hashlib
    h = hashlib.sha256()
    for path, rel in items:
        h.update(rel.encode("utf-8"))
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="备份 data/ 到 backups/")
    ap.add_argument("--retain", type=int, default=30, help="保留最近几份，默认 30")
    ap.add_argument("--force", action="store_true", help="内容没变也强制新建一份")
    ap.add_argument("--keep", help="清理旧备份时保留指定文件")
    args = ap.parse_args()
    if args.retain < 1:
        ap.error("--retain 至少为 1")

    if not DATA.is_dir():
        print(f"错误：找不到 data 目录 {DATA}", file=sys.stderr)
        return 1

    items = collect()
    h = digest(items)

    if not args.force and MANIFEST.is_file():
        try:
            last = json.loads(MANIFEST.read_text(encoding="utf-8"))
            if last.get("hash") == h and (DEST / last["file"]).is_file():
                print(f"内容未变，跳过备份（与 {last.get('file', '上一份')} 相同）。")
                print("  要强制新建一份：python scripts/backup.py --force")
                return 0
        except Exception:
            pass

    DEST.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    zpath = DEST / f"data-{stamp}-{secrets.token_hex(8)}.zip"

    count = len(items)
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=DEST) as tmp:
        draft = Path(tmp) / "snapshot.zip"
        with zipfile.ZipFile(draft, "w", zipfile.ZIP_DEFLATED) as zf:
            for path, rel in items:
                zf.write(path, rel)
        draft.replace(zpath)
        manifest = Path(tmp) / "manifest.json"
        manifest.write_text(json.dumps({"hash": h, "file": zpath.name,
                                        "at": stamp, "files": count},
                                       ensure_ascii=False, indent=2), encoding="utf-8")
        manifest.replace(MANIFEST)

    size_mb = zpath.stat().st_size / 1024 / 1024
    print(f"已备份：{zpath}")
    print(f"  {count} 个文件，{size_mb:.2f} MB")

    archives = sorted(DEST.glob("data-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    remove = [p for p in archives[args.retain:] if p.name not in (args.keep, zpath.name)]
    for p in remove:
        p.unlink()
    if remove:
        print(f"清理旧备份 {len(remove)} 份，保留最近 {args.retain} 份")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
