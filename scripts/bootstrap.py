#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""首次运行初始化：把 seed/ 里的小样本数据拷到 data/，已存在的文件绝不覆盖。

用法：
    python scripts/bootstrap.py          # 缺什么补什么
    python scripts/bootstrap.py --check  # 只报告，不写盘
"""
from __future__ import annotations

import shutil
import json
import subprocess
import sys
from pathlib import Path

from verify import SNAPSHOT_FN

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "seed"
DATA = ROOT / "data"

DIRS = [
    "agent/sessions", "agent/uploads", "agent/preview", "agent/backups",
    "templates", "favorites", "specs", "inbox", "knowledge",
    "outputs", "profile", "state", "baselines",
]


def bootstrap_baselines(check: bool) -> list[str]:
    made = []
    for meta_path in sorted((SEED / "templates").glob("*/fields.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        name = meta["template"]
        target = DATA / "baselines" / f"{name}.json"
        source = meta_path.parent / meta["source"]
        installed = DATA / source.relative_to(SEED)
        if target.exists() or (not installed.is_file() and not check):
            continue
        if installed.is_file() and installed.read_bytes() != source.read_bytes():
            continue
        made.append(f"生成校验基线 data/baselines/{name}.json")
        if not check:
            baseline = SNAPSHOT_FN[source.suffix.lower()](source)
            baseline["forbidden"] = sorted(set(baseline.get("forbidden", []))
                                           | set(meta.get("forbidden", [])))
            try:
                with target.open("x", encoding="utf-8") as file:
                    json.dump(baseline, file, ensure_ascii=False, indent=2)
            except FileExistsError:
                pass
    return made


def bootstrap(check: bool = False) -> list[str]:
    made: list[str] = []
    for rel in DIRS:
        d = DATA / rel
        if not d.exists():
            made.append(f"建目录 data/{rel}")
            if not check:
                d.mkdir(parents=True, exist_ok=True)
    if SEED.is_dir():
        for src in SEED.rglob("*"):
            if not src.is_file():
                continue
            rel = src.relative_to(SEED)
            # knowledge_src 是入库素材，不直接落到 data/
            if rel.parts and rel.parts[0] == "knowledge_src":
                continue
            target = DATA / rel
            if target.exists():
                continue
            made.append(f"补文件 data/{target.relative_to(DATA).as_posix()}")
            if not check:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)

    made.extend(bootstrap_baselines(check))

    # 知识库索引不存在时，用 seed 素材跑一次入库，让「检索」开箱可用
    kb_src = SEED / "knowledge_src"
    if kb_src.is_dir() and not (DATA / "knowledge" / "index.json").exists():
        for topic_dir in sorted(p for p in kb_src.iterdir() if p.is_dir()):
            made.append(f"入库样本 data/knowledge/{topic_dir.name}")
            if not check:
                subprocess.run([sys.executable, str(ROOT / "scripts" / "ingest.py"),
                                str(topic_dir), "--topic", topic_dir.name],
                               cwd=str(ROOT), capture_output=True, timeout=120)
    return made


def main() -> int:
    check = "--check" in sys.argv
    if not SEED.is_dir():
        print("没有 seed/ 目录，跳过初始化", file=sys.stderr)
        return 1
    made = bootstrap(check)
    if not made:
        print("data/ 已经完整，无需初始化")
        return 0
    print(("将执行" if check else "已执行") + f" {len(made)} 项：")
    for line in made[:20]:
        print("  -", line)
    if len(made) > 20:
        print(f"  … 还有 {len(made) - 20} 项")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
