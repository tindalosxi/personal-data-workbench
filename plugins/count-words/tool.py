#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""示例插件：统计字数。

约定：从 stdin 读 JSON 参数，把结果以文本打到 stdout；退出码非 0 视为失败。
纯标准库，不依赖项目内其他模块，方便分发给别人。
"""
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return text


def plain_text(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8", "gbk", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def main() -> int:
    try:
        args = json.load(sys.stdin)
    except Exception:
        print("参数不是合法 JSON")
        return 1
    rel = str(args.get("path") or "").strip()
    if not rel:
        print("缺少 path 参数")
        return 1
    target = (ROOT / rel).resolve()
    if ROOT not in target.parents and target != ROOT:
        print("路径不在项目目录内，拒绝")
        return 1
    if not target.is_file():
        print(f"文件不存在：{rel}")
        return 1

    if target.suffix.lower() == ".docx":
        text = docx_text(target)
    elif target.suffix.lower() in {".md", ".txt", ".csv", ".json"}:
        text = plain_text(target)
    else:
        print(f"暂不支持 {target.suffix}（支持 .docx/.md/.txt/.csv/.json）")
        return 1

    chars = len(re.sub(r"\s", "", text))
    paragraphs = len([p for p in text.splitlines() if p.strip()])
    print(f"文件：{rel}\n字符数（不含空白）：{chars}\n段落/行数：{paragraphs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
