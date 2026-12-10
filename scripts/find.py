#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""库里有什么、在哪 —— 30 秒定位任意一份知识。

检索纪律（prompts/00-主提示词.md）是"先 index → 再 digest → 最后才看原文"。
这个脚本就是那条纪律的可执行版本：先给索引命中，再给摘要片段，最后给原文路径。

用法
----
    python scripts/find.py 年假                       # 关键词检索
    python scripts/find.py 预算 --topic 项目           # 限定主题
    python scripts/find.py 386 --grep                 # 直接搜原件与切片全文
    python scripts/find.py --list                     # 列出全部主题与文件

退出码：0 有命中；1 没命中（明说库里没有，不要拿常识冒充）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "data" / "knowledge"
INDEX_JSON = KNOWLEDGE / "index.json"


def load_entries() -> list[dict]:
    if not INDEX_JSON.is_file():
        return []
    try:
        return json.loads(INDEX_JSON.read_text(encoding="utf-8")).get("documents", [])
    except Exception:
        return []


def snippet(text: str, keyword: str, width: int = 60) -> str:
    idx = text.find(keyword)
    if idx < 0:
        return ""
    start = max(0, idx - width // 2)
    return text[start:start + width].replace("\n", " ")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="知识库检索")
    ap.add_argument("keyword", nargs="?", help="关键词")
    ap.add_argument("--topic", help="限定主题目录")
    ap.add_argument("--grep", action="store_true", help="连原件与切片全文一起搜")
    ap.add_argument("--list", action="store_true", help="列库")
    args = ap.parse_args(argv)

    entries = load_entries()
    if args.list or not args.keyword:
        if not entries:
            print("库是空的。先把文件丢进 data/inbox/，再跑 scripts/ingest.py。")
            return 1
        by_topic: dict[str, list[dict]] = {}
        for e in entries:
            by_topic.setdefault(e["topic"], []).append(e)
        for topic, items in sorted(by_topic.items()):
            print(f"\n[{topic}]  {len(items)} 份")
            for e in items:
                print(f"  - {e['title']}　{e['chars']} 字　{e['ingested']}　"
                      f"{e['summary_one']}")
                print(f"    原件：data/knowledge/{topic}/source/{e['file']}")
        return 0

    kw = args.keyword
    hits: list[tuple[str, dict, str]] = []
    for e in entries:
        if args.topic and e["topic"] != args.topic:
            continue
        blob = " ".join([e.get("title", ""), e.get("summary_one", ""),
                         e.get("summary_para", ""), " ".join(e.get("points", [])),
                         " ".join(e.get("keywords", []))])
        if kw in blob:
            hits.append(("索引/摘要", e, snippet(blob, kw)))

    # 索引没命中就自动下沉到全文（原文只出片段，不进上下文）
    if not hits or args.grep:
        for e in entries:
            if args.topic and e["topic"] != args.topic:
                continue
            if any(h[1] is e for h in hits) and not args.grep:
                continue
            topic_dir = KNOWLEDGE / e["topic"]
            for path in sorted(topic_dir.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in (".md", ".txt", ".csv", ".json"):
                    continue
                if path.parent.name not in ("source", "chunks"):
                    continue
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                if kw in text:
                    where = "原文" if path.parent.name == "source" else "切片"
                    hits.append((where, e, snippet(text, kw, 80) or path.name))
                    break

    if not hits:
        print(f"库里没有命中「{kw}」。")
        print("→ 不要用常识猜。可以说'库里没有'，或先把相关文件入库。")
        return 1

    print(f"命中 {len(hits)} 处（关键词「{kw}」）\n")
    seen = set()
    for kind, e, snip in hits:
        key = (e["topic"], e["title"], kind)
        if key in seen:
            continue
        seen.add(key)
        print(f"[{e['topic']}] {e['title']}　({kind})")
        if snip:
            print(f"    …{snip}…")
        print(f"    摘要：data/knowledge/{e['topic']}/digest.md")
        print(f"    原文：data/knowledge/{e['topic']}/source/{e['file']}")
        print()
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))
