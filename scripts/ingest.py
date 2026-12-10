#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识入库 —— 原件进库、摘要进索引，原文永不进上下文。

对应 prompts/30-知识入库.md 的第 1~5 步：
1. 识别类型（解析不了就明说，不硬编）
2. 归档到 data/knowledge/{主题}/source/，原名保存不转码
3. 三级摘要（一句话 / 一段话 / 结构化要点）写进 {主题}/digest.md
4. 超过 5000 字按章节切 ≤1500 字的块，放 {主题}/chunks/
5. 更新 data/index.md 与 data/knowledge/index.json

摘要由脚本"抽取"而不是"生成"：取首段、标题、数字/日期密集句。
这是有意的——没读过的内容不许让模型瞎总结。摘要里带 [自动抽取] 标记，
重要文件请人工或 agent 再润色一遍。

用法
----
    python scripts/ingest.py data/inbox/某个文件.md
    python scripts/ingest.py data/inbox --topic 制度        # 整个目录
    python scripts/ingest.py 文件.docx --title 自定义标题 --keywords 年假,调休
    python scripts/ingest.py 文件.pdf --dry-run             # 只识别，不落盘

退出码：0 成功；1 有文件解析失败（其余照常入库）；2 用法错
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
KNOWLEDGE = DATA / "knowledge"
INDEX_JSON = KNOWLEDGE / "index.json"
INDEX_MD = DATA / "index.md"

SUPPORTED = {".md", ".txt", ".csv", ".json", ".docx", ".xlsx", ".pptx", ".html", ".htm"}
CHUNK_LIMIT = 1500
CHUNK_TRIGGER = 5000


@dataclass
class Doc:
    path: Path
    topic: str
    title: str
    text: str
    meta: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 解析

def strip_md(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_`>#]", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def read_docx(path: Path) -> str:
    from docx import Document
    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def read_xlsx(path: Path, max_rows: int = 500) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True, read_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(f"## 工作表：{ws.title}")
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= max_rows:
                parts.append(f"……（超过 {max_rows} 行，只入前 {max_rows} 行）")
                break
            cells = [str(v).strip() for v in row if v not in (None, "")]
            if cells:
                parts.append(" | ".join(cells))
    wb.close()
    return "\n".join(parts)


def read_pptx(path: Path) -> str:
    from pptx import Presentation
    prs = Presentation(str(path))
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        parts.append(f"## 第 {i} 页")
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text.strip())
    return "\n".join(parts)


def read_any(path: Path) -> tuple[str, str]:
    """返回 (纯文本, 类型说明)。解析不了抛 ValueError，不编内容。"""
    ext = path.suffix.lower()
    if ext in (".md", ".txt", ".csv", ".json"):
        raw = path.read_text(encoding="utf-8", errors="replace")
        return (strip_md(raw) if ext == ".md" else raw), f"纯文本 {ext}"
    if ext == ".docx":
        return read_docx(path), "Word"
    if ext == ".xlsx":
        return read_xlsx(path), "Excel"
    if ext == ".pptx":
        return read_pptx(path), "PPT"
    if ext in (".html", ".htm"):
        raw = path.read_text(encoding="utf-8", errors="replace")
        raw = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S)
        raw = re.sub(r"<[^>]+>", " ", raw)
        return re.sub(r"\s{2,}", " ", raw).strip(), "HTML"
    if ext == ".pdf":
        raise ValueError("PDF 不解析：本项目没有 PDF 抽取依赖。"
                         "请另存为 docx 再入库，或用 pdftotext 手工转一份。")
    if ext in (".doc", ".xls", ".ppt"):
        raise ValueError(f"{ext} 是旧二进制格式，先另存为 {ext}x 再入库。")
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
        raise ValueError("图片不解析：没有 OCR 就不能声称读懂了内容。"
                         "需要的话先人工转文字，再入库。")
    raise ValueError(f"不支持的类型：{ext or '（无扩展名）'}")


# ---------------------------------------------------------------- 摘要

def first_meaningful(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("##") and not re.fullmatch(r"[-=—_ ]+", s):
            return s
    return text.strip()[:80]


def summarize(text: str, title: str) -> tuple[str, str, list[str]]:
    """抽取式摘要：一句话 / 一段话 / 结构化要点。不臆造，宁可留空。"""
    clean = re.sub(r"\s+", " ", text).strip()
    one = first_meaningful(text)
    one = re.sub(r"\s+", " ", one)[:40]

    para = clean[:200] + ("…" if len(clean) > 200 else "")

    points: list[str] = []
    # 优先抽带数字/日期/百分比的句子，这类通常是可引用事实
    for sent in re.split(r"[。！？；\n]", text):
        s = sent.strip(" -—·\t|")
        if not s or len(s) < 6:
            continue
        if re.search(r"\d", s) and re.search(r"(元|万|%|天|年|月|日|个|工日|小时)", s):
            points.append(s[:90])
        if len(points) >= 8:
            break
    if not points:
        for sent in re.split(r"[。！？\n]", text):
            s = sent.strip(" -—·\t|")
            if len(s) >= 10:
                points.append(s[:90])
            if len(points) >= 5:
                break
    return one or title, para, points


def chunk_text(text: str) -> list[tuple[str, str]]:
    """按章节/段落边界切块，每块 ≤1500 字。返回 [(标题, 块内容)]。"""
    if len(text) <= CHUNK_TRIGGER:
        return [("全文", text)]

    blocks: list[tuple[str, str]] = []
    current_head = "开头"
    buf: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal buf, size
        if buf:
            blocks.append((current_head, "\n".join(buf).strip()))
            buf, size = [], 0

    for line in text.splitlines():
        s = line.rstrip()
        if re.match(r"^#{1,3}\s", s) or re.match(r"^第[一二三四五六七八九十百]+[章节条]", s):
            flush()
            current_head = s.strip("# ").strip()[:40] or "未命名章节"
        if size + len(s) > CHUNK_LIMIT and buf:
            flush()
        buf.append(s)
        size += len(s) + 1
    flush()
    return blocks or [("全文", text)]


# ---------------------------------------------------------------- 落盘

def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def load_index() -> dict:
    if INDEX_JSON.is_file():
        try:
            return json.loads(INDEX_JSON.read_text(encoding="utf-8"))
        except Exception:
            return {"documents": []}
    return {"documents": []}


def save_index(index: dict) -> None:
    KNOWLEDGE.mkdir(parents=True, exist_ok=True)
    INDEX_JSON.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_name(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", name)[:60] or "未命名"


def rebuild_digest(topic_dir: Path, entries: list[dict]) -> None:
    """按 index.json 重建该主题的 digest.md（幂等，重复入库不会堆重复段落）。"""
    lines = [f"# {topic_dir.name} · 知识摘要", "",
             "> 由 scripts/ingest.py 自动抽取生成。一句话用于检索判断，要点用于引用。",
             "> 标注 [自动抽取] 的部分没经过人工核对，引用前先看一眼原文。", ""]
    for e in entries:
        lines += [
            f"## {e['title']}",
            "",
            f"> 原件：`source/{e['file']}`　入库：{e['ingested']}　"
            f"长度：{e['chars']} 字　切片：{e['chunks']} 块",
            "",
            "**一句话**：" + e["summary_one"],
            "",
            "**一段话**：" + e["summary_para"],
            "",
            "**结构化要点**（[自动抽取]）：",
            "",
        ]
        if e["points"]:
            for p in e["points"]:
                lines.append(f"- {p}")
        else:
            lines.append("- （未抽到明显的数字/结论句，请人工补）")
        lines.append("")
    (topic_dir / "digest.md").write_text("\n".join(lines), encoding="utf-8")


def update_index_md(index: dict) -> None:
    """重建 data/index.md 的"知识库"表（在 ## 知识库 与下一个 ## 之间）。"""
    text = INDEX_MD.read_text(encoding="utf-8") if INDEX_MD.is_file() else "# 总索引\n"
    docs = index.get("documents", [])

    by_topic: dict[str, list[dict]] = {}
    for d in docs:
        by_topic.setdefault(d["topic"], []).append(d)

    table = ["| 主题 | 文件数 | 最后更新 | 路径 | 一句话摘要 |",
             "|---|---|---|---|---|"]
    for topic, items in sorted(by_topic.items()):
        latest = max(i["ingested"] for i in items)
        one = items[-1]["summary_one"]
        table.append(f"| {topic} | {len(items)} | {latest} | `knowledge/{topic}/` | {one} |")
    if not by_topic:
        table.append("| _(空)_ | | | | |")

    block = "## 知识库\n\n" + "\n".join(table) + "\n"
    pattern = re.compile(r"## 知识库\n.*?(?=\n## )", re.S)
    if pattern.search(text):
        text = pattern.sub(block + "\n", text, count=1)
    else:
        text = text.rstrip() + "\n\n" + block
    INDEX_MD.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- 主流程

def guess_topic(doc: Doc) -> str:
    """主题按内容判断，不按文件名。判断不了就放 _未分类（prompts 允许）。"""
    t = doc.text[:2000]
    rules = [
        (r"(休假|请假|年假|调休|考勤|工资|薪酬|报销|制度)", "制度"),
        (r"(预算|成本|费用|合同|报价|发票|结算)", "项目"),
        (r"(项目|需求|里程碑|排期|上线|评审|迭代)", "项目"),
        (r"(政策|法规|条例|标准|规范|条例|办法)", "政策"),
        (r"(培训|课程|学习|考试|教材)", "学习"),
    ]
    for pat, topic in rules:
        if re.search(pat, t):
            return topic
    return "_未分类"


def ingest_one(path: Path, topic: str | None, title: str | None,
               keywords: list[str], dry_run: bool) -> dict | None:
    text, kind = read_any(path)
    if not text.strip():
        print(f"! 跳过（内容为空）：{path.name}")
        return None

    doc = Doc(path=path, topic=topic or "_未分类", title=title or path.stem, text=text)
    if not topic:
        doc.topic = guess_topic(doc)

    digest = hash_text(text)
    index = load_index()
    dup = next((d for d in index["documents"] if d["sha256"] == digest), None)
    if dup:
        print(f"= 已入库，跳过：{path.name}（主题 {dup['topic']}）")
        return dup

    topic_dir = KNOWLEDGE / doc.topic
    src_dir = topic_dir / "source"
    chunk_dir = topic_dir / "chunks"
    src_dir.mkdir(parents=True, exist_ok=True)
    chunk_dir.mkdir(parents=True, exist_ok=True)

    if dry_run:
        print(f"[dry-run] {path.name} → {kind}，{len(text)} 字，主题={doc.topic}")
        return {"title": doc.title, "topic": doc.topic, "dry_run": True}

    # 1. 原件：原名保存，不转码不改名。同一份文件内容变了就原地更新（更新不产生第二份）
    target = src_dir / path.name
    updated = target.exists()
    if updated and target.read_bytes() != path.read_bytes():
        try:
            target.write_bytes(path.read_bytes())
        except PermissionError:          # 原件设了只读，先解除再写
            import os
            os.chmod(target, 0o666)
            target.write_bytes(path.read_bytes())
        print(f"  ↑ 更新已存在文件：{target.name}")
    elif not updated:
        target.write_bytes(path.read_bytes())

    # 2. 切片
    slug = safe_name(path.stem)
    old = list(chunk_dir.glob(f"{slug}-*.md"))
    blocks = chunk_text(text)
    for f in old:  # 同一份文件重新入库时只替换它自己的切片
        f.unlink()
    for i, (head, body) in enumerate(blocks, 1):
        (chunk_dir / f"{slug}-{i:02d}.md").write_text(
            f"# {doc.title} · {head}\n\n> 位置：{i}/{len(blocks)}　来源：source/{path.name}\n\n{body}\n",
            encoding="utf-8")

    # 3. 三级摘要
    one, para, points = summarize(text, doc.title)
    entry = {
        "sha256": digest,
        "topic": doc.topic,
        "title": doc.title,
        "file": target.name,
        "orig_path": str(path),
        "type": kind,
        "bytes": path.stat().st_size,
        "chars": len(text),
        "chunks": len(blocks),
        "ingested": date.today().isoformat(),
        "keywords": keywords or sorted({w for w in re.findall(r"[A-Za-z_]{3,}|[\u4e00-\u9fa5]{2,4}", text[:4000]) if len(w) >= 2})[:12],
        "summary_one": one,
        "summary_para": para,
        "points": points,
    }
    index["documents"] = [d for d in index["documents"] if d["sha256"] != digest]
    # 同一主题下同名文件视为"更新"，替换旧条目而不是留两份
    index["documents"] = [d for d in index["documents"]
                          if not (d["topic"] == doc.topic and d["file"] == target.name)]
    index["documents"].append(entry)
    save_index(index)

    # 4. digest.md 与总索引
    rebuild_digest(topic_dir, [d for d in index["documents"] if d["topic"] == doc.topic])
    update_index_md(index)

    print(f"+ 已入库：{path.name}")
    print(f"  主题：{doc.topic}　类型：{kind}　{len(text)} 字　切片 {len(blocks)} 块")
    print(f"  一句话：{one}")
    print(f"  原件：{target.relative_to(ROOT)}")
    print(f"  摘要：{(topic_dir / 'digest.md').relative_to(ROOT)}")
    return entry


def collect(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        if p.is_dir():
            out.extend(sorted(f for f in p.rglob("*")
                              if f.is_file() and not f.name.startswith(".")))
        else:
            out.append(p)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="知识入库")
    ap.add_argument("paths", nargs="+", help="文件或目录")
    ap.add_argument("--topic", help="主题目录名；不给就按内容猜")
    ap.add_argument("--title", help="标题；不给就用文件名")
    ap.add_argument("--keywords", help="关键词，逗号分隔；不给就自动抽")
    ap.add_argument("--dry-run", action="store_true", help="只识别，不落盘")
    args = ap.parse_args(argv)

    keywords = [k.strip() for k in (args.keywords or "").split(",") if k.strip()]
    files = collect([Path(p) for p in args.paths])
    if not files:
        print("没有找到可入库的文件", file=sys.stderr)
        return 2

    failed = 0
    unsupported = 0
    for path in files:
        if not path.is_file():
            print(f"! 不存在：{path}", file=sys.stderr)
            failed += 1
            continue
        try:
            ingest_one(path, args.topic, args.title, keywords, args.dry_run)
        except ValueError as exc:
            print(f"! 无法入库 {path.name}：{exc}", file=sys.stderr)
            if "图片" in str(exc) or "扫描" in str(exc):
                unsupported += 1
            failed += 1   # 图片/扫描件也算拒绝：让调用方明确「这几份没进去」
        except Exception as exc:  # 解析层出错也要说清楚，不静默
            print(f"! {path.name} 入库出错：{type(exc).__name__}: {exc}", file=sys.stderr)
            failed += 1
    if unsupported:
        print(f"（其中 {unsupported} 个是图片/扫描件：没有 OCR 就不假装读懂）")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main(sys.argv[1:]))
