#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在没有 Git 命令行的机器上初始化仓库并做首次提交（纯 Python，用 dulwich）。

用法：
    python scripts/git_init.py             # 初始化 + 首次提交
    python scripts/git_init.py --status    # 只看会提交哪些文件

装了 Git 之后仍然可以用官方命令行；两者互不影响。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_PREFIX = ("data/", "backups/", "logs/", "scratch/", "dist/", "desktop/runtime/", "desktop/dist/",
               "__pycache__/", ".venv/", "venv/", "node_modules/", ".git/")
SKIP_SUFFIX = {".pyc", ".pyo", ".log"}
SKIP_NAMES = {"Thumbs.db", ".DS_Store", "desktop.ini"}


def wanted(rel: Path) -> bool:
    posix = rel.as_posix()
    if any(posix == p.rstrip("/") or posix.startswith(p) for p in SKIP_PREFIX):
        return False
    if rel.name in SKIP_NAMES or rel.suffix in SKIP_SUFFIX:
        return False
    parts = posix.split("/")
    # tests/ 下划线开头的是本地草稿（截图、一次性脚本），不进仓库
    if parts[0] == "tests" and rel.name.startswith("_"):
        return False
    # seed 里的示例数据要进仓库
    return True


def collect() -> list[str]:
    out = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if wanted(rel):
            out.append(rel.as_posix())
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="只列出会提交的文件")
    ap.add_argument("--message", default="chore: initial import of personal data hub / document factory")
    args = ap.parse_args()

    files = collect()
    print(f"将纳入版本控制：{len(files)} 个文件")
    if args.status:
        for f in files[:20]:
            print("  " + f)
        if len(files) > 20:
            print(f"  … 其余 {len(files) - 20} 个")
        return 0

    try:
        from dulwich import porcelain
        from dulwich.repo import Repo
    except ImportError:
        print("缺少 dulwich：pip install dulwich")
        return 1

    gitdir = ROOT / ".git"
    if gitdir.is_dir():
        repo = Repo(str(ROOT))
        print("仓库已存在，追加提交")
    else:
        repo = porcelain.init(str(ROOT))
        # dulwich 的 init 不支持指定默认分支，手动把 HEAD 指到 main
        try:
            repo.refs.set_symbolic_ref(b"HEAD", b"refs/heads/main")
        except Exception as exc:
            print("设置默认分支失败（不影响提交）：", exc)
        print("已初始化仓库（main）")

    porcelain.add(repo, paths=files)
    author = b"doc-factory <doc-factory@local>"
    porcelain.commit(repo, message=args.message.encode("utf-8"), author=author, committer=author)
    head = repo.head().decode()
    print(f"已提交：{head[:10]}（{len(files)} 个文件）")
    print()
    print("下一步（在 GitHub 建空仓库后）：")
    print("  git remote add origin <仓库地址>")
    print("  git push -u origin main")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
