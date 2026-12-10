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
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DEST = ROOT / "backups"
EXCLUDE_TOP = {"outputs", "inbox"}
EXCLUDE_FILES = {"data/agent/config.json"}  # 里面有 API key，不进备份包
EXCLUDE_PREFIX = {"data/agent/desktop-profile"}  # Electron 缓存目录，运行中会被锁住
MANIFEST = DEST / ".manifest.json"


def collect() -> list[tuple[Path, str]]:
    items = []
    for item in sorted(DATA.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(ROOT)
        if len(rel.parts) > 1 and rel.parts[1] in EXCLUDE_TOP:
            continue
        if rel.as_posix() in EXCLUDE_FILES:
            continue
        if any(rel.as_posix().startswith(p) for p in EXCLUDE_PREFIX):
            continue
        items.append((item, rel.as_posix()))
    return items


def digest(items: list[tuple[Path, str]]) -> str:
    import hashlib
    h = hashlib.sha256()
    for path, rel in items:
        h.update(rel.encode("utf-8"))
        h.update(path.read_bytes())
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="备份 data/ 到 backups/")
    ap.add_argument("--retain", type=int, default=30, help="保留最近几份，默认 30")
    ap.add_argument("--force", action="store_true", help="内容没变也强制新建一份")
    args = ap.parse_args()

    if not DATA.is_dir():
        print(f"错误：找不到 data 目录 {DATA}", file=sys.stderr)
        return 1

    items = collect()
    h = digest(items)

    if not args.force and MANIFEST.is_file():
        try:
            last = json.loads(MANIFEST.read_text(encoding="utf-8"))
            if last.get("hash") == h:
                print(f"内容未变，跳过备份（与 {last.get('file', '上一份')} 相同）。")
                print("  要强制新建一份：python scripts/backup.py --force")
                return 0
        except Exception:
            pass

    DEST.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    zpath = DEST / f"data-{stamp}.zip"

    count = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, rel in items:
            zf.write(path, rel)
            count += 1

    MANIFEST.write_text(json.dumps({"hash": h, "file": zpath.name,
                                    "at": stamp, "files": count},
                                   ensure_ascii=False, indent=2), encoding="utf-8")

    size_mb = zpath.stat().st_size / 1024 / 1024
    print(f"已备份：{zpath}")
    print(f"  {count} 个文件，{size_mb:.2f} MB")

    archives = sorted(DEST.glob("data-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    remove = archives[args.retain:]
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
