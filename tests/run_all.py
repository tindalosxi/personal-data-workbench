#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一回归入口：一次跑完模板、格式、Office 三套自动项。

用法：
    python tests/run_all.py        # 全跑，只打印结论
    python tests/run_all.py -v     # 同时打印每套的原始输出

退出码：0 全过；1 有失败
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

# Windows 控制台默认 GBK，符号会炸；统一用 UTF-8 输出
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
SUITES = [
    ("模板回归", ["tests/run_cases.py"]),
    ("格式解析", ["tests/test_format.py"]),
    ("Office 读写", ["tests/test_office.py"]),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    # 新 clone 下来 data/ 是空的，先补齐 seed，否则模板类用例必然失败
    boot = subprocess.run([sys.executable, "scripts/bootstrap.py"], cwd=str(ROOT),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    first = (boot.stdout or "").strip().splitlines()
    if first:
        print(f"初始化：{first[0]}", flush=True)

    failed = []
    for name, cmd in SUITES:
        print(f"→ {name} …", flush=True)
        r = subprocess.run([sys.executable, *cmd], cwd=str(ROOT),
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        tail = (r.stdout or "").strip().splitlines()
        summary = next((l for l in reversed(tail) if "通过" in l or "FAIL" in l), "")
        ok = r.returncode == 0
        print(f"  {'✓' if ok else '✗'} {summary or ('退出码 ' + str(r.returncode))}", flush=True)
        if args.verbose or not ok:
            print((r.stdout or "")[-2000:])
            if r.stderr:
                print((r.stderr or "")[-1000:])
        if not ok:
            failed.append(name)

    print()
    if failed:
        print(f"有 {len(failed)} 套没过：{'、'.join(failed)}")
        return 1
    print(f"全部通过（{len(SUITES)} 套）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
