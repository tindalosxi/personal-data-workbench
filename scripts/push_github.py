#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 dulwich 把本地 main 推到 GitHub（不需要装 git）。

用法：
    set GH_TOKEN=ghp_xxx && python scripts/push_github.py <owner>/<repo>
    python scripts/push_github.py <owner>/<repo>            # 读 GH_TOKEN

token 只在内存里拼 URL，不会写进 .git/config。
"""
from __future__ import annotations

import os
import sys

from dulwich import porcelain
from dulwich.repo import Repo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_slug(raw: str) -> str:
    """接受 owner/repo、https://github.com/owner/repo、…/repo.git 三种写法。"""
    s = raw.strip().strip("/")
    s = s.replace("https://github.com/", "").replace("http://github.com/", "")
    s = s.replace("git@github.com:", "").replace(".git", "")
    parts = [p for p in s.split("/") if p]
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return ""


def main() -> int:
    if len(sys.argv) < 2:
        print("用法：python scripts/push_github.py <owner>/<repo 或仓库地址>", file=sys.stderr)
        return 2
    slug = parse_slug(sys.argv[1])
    if not slug:
        print(f"仓库地址看不懂：{sys.argv[1]}", file=sys.stderr)
        return 2
    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        print("缺少 GH_TOKEN 环境变量（GitHub 个人访问令牌）", file=sys.stderr)
        return 2

    url = f"https://x-access-token:{token}@github.com/{slug}.git"
    repo = Repo(ROOT)
    print(f"推送 → https://github.com/{slug}")
    try:
        result = porcelain.push(repo, url, "refs/heads/main:refs/heads/main")
    except Exception as exc:
        msg = str(exc)
        low = msg.lower()
        if any(k in low for k in ("authentication", "unauthorized", "no valid credentials", "401", "403")):
            print("推送失败：令牌无效或没有写权限。确认勾了 repo 权限，且仓库名没写错。", file=sys.stderr)
        elif "not found" in low or "404" in low:
            print("推送失败：仓库不存在。先在 GitHub 上建空仓库（不要勾 README / LICENSE）。", file=sys.stderr)
        else:
            print(f"推送失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    # 成功后把 origin 指向不带 token 的地址，方便以后自己 git push
    try:
        cfg = repo.get_config()
        cfg.set((b"remote", b"origin"), b"url", f"https://github.com/{slug}.git".encode())
        cfg.set((b"remote", b"origin"), b"fetch", b"+refs/heads/*:refs/remotes/origin/*")
        cfg.write_to_path()
    except Exception as exc:
        print(f"（origin 没写上：{exc}）")

    print("完成：", result)
    print(f"仓库地址：https://github.com/{slug}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
