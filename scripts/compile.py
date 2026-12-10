#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模板编译（向导用）—— 把一份真实文件变成可复用的模板目录。

流程：
  scan  ：读出可当槽位的文字片段 + 版式信息（字体、字号、表格）
  create：把选中的片段换成 {{槽位}}，生成 五件套 + 基线 + 通用 render.py

为什么不做"全自动识别槽位"：
  谁是固定文字、谁是每次要改的，只有用户知道。自动猜一定会把标题也划成槽位，
  生成出来的文档标题跟着变，比不做还糟。所以这里只做"列出候选 + 按你指的换"。

用法：
  python scripts/compile.py scan  data/inbox/请假条.docx
  python scripts/compile.py create --name 请假单 --source data/inbox/请假条.docx \
      --pair "张三=姓名" --pair "2026年12月8日=填写日期"
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "data" / "templates"
BASELINES = ROOT / "data" / "baselines"
GENERIC_RENDER = ROOT / "scripts" / "template_render.py"
VERIFY = ROOT / "scripts" / "verify.py"


# ---------------------------------------------------------------- 解析

def _docx_units(path: Path) -> list[str]:
    from docx import Document
    doc = Document(str(path))
    out = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                if cell.text.strip():
                    out.append(cell.text.strip())
    for sec in doc.sections:
        for part in (sec.header, sec.footer):
            for p in part.paragraphs:
                if p.text.strip():
                    out.append(p.text.strip())
    return out


def _xlsx_units(path: Path) -> list[str]:
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.strip():
                    out.append(cell.value.strip())
    wb.close()
    return out


def _pptx_units(path: Path) -> list[str]:
    from pptx import Presentation
    prs = Presentation(str(path))
    out = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    if p.text.strip():
                        out.append(p.text.strip())
    return out


def _docx_stats(path: Path) -> dict:
    from docx import Document
    doc = Document(str(path))
    fonts, sizes = set(), set()
    for p in doc.paragraphs:
        for r in p.runs:
            if r.font.name:
                fonts.add(r.font.name)
            if r.font.size:
                sizes.add(round(r.font.size.pt, 1))
    sec = doc.sections[0]
    return {
        "fonts": sorted(fonts),
        "sizes": sorted(sizes),
        "paper": f"{sec.page_width.cm:.1f}×{sec.page_height.cm:.1f}cm",
        "margins": f"{sec.top_margin.cm:.1f}/{sec.bottom_margin.cm:.1f}/"
                   f"{sec.left_margin.cm:.1f}/{sec.right_margin.cm:.1f}cm",
        "tables": [{"rows": len(t.rows), "cols": len(t.columns)} for t in doc.tables],
    }


def scan_file(path: Path) -> dict:
    ext = path.suffix.lower()
    if ext == ".docx":
        units, stats = _docx_units(path), _docx_stats(path)
    elif ext == ".xlsx":
        units, stats = _xlsx_units(path), {}
    elif ext == ".pptx":
        units, stats = _pptx_units(path), {}
    else:
        raise ValueError(f"暂不支持编译 {ext}（支持 docx / xlsx / pptx）")

    seen, candidates = set(), []
    for u in units:
        if u in seen:
            continue
        seen.add(u)
        if 1 <= len(u) <= 40:
            candidates.append({"text": u, "len": len(u)})
    return {"file": path.name, "kind": ext.lstrip("."), "stats": stats,
            "units": units[:200], "candidates": candidates[:120]}


# ---------------------------------------------------------------- 划槽

def _replace_docx(path: Path, pairs: list[tuple[str, str]]) -> int:
    from docx import Document
    doc = Document(str(path))

    def repl(paragraphs) -> int:
        n = 0
        for para in paragraphs:
            runs = para.runs
            if not runs:
                continue
            joined = "".join(r.text for r in runs)
            changed = joined
            for old, slot in pairs:
                if old in changed:
                    changed = changed.replace(old, "{{" + slot + "}}")
                    n += 1
            if changed != joined:
                runs[0].text = changed
                for r in runs[1:]:
                    r.text = ""
        return n

    hits = repl(doc.paragraphs)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                hits += repl(cell.paragraphs)
    for sec in doc.sections:
        for part in (sec.header, sec.footer):
            hits += repl(part.paragraphs)
    doc.save(str(path))
    return hits


def _replace_xlsx(path: Path, pairs: list[tuple[str, str]]) -> int:
    from openpyxl import load_workbook
    wb = load_workbook(path)
    hits = 0
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if not isinstance(cell.value, str):
                    continue
                text = cell.value
                for old, slot in pairs:
                    if old in text:
                        text = text.replace(old, "{{" + slot + "}}")
                        hits += 1
                cell.value = text
    wb.save(path)
    return hits


def _replace_pptx(path: Path, pairs: list[tuple[str, str]]) -> int:
    from pptx import Presentation
    prs = Presentation(str(path))
    hits = 0
    for slide in prs.slides:
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            for para in shape.text_frame.paragraphs:
                for run in para.runs:
                    for old, slot in pairs:
                        if old in run.text:
                            run.text = run.text.replace(old, "{{" + slot + "}}")
                            hits += 1
    prs.save(str(path))
    return hits


def create_template(name: str, source: Path, pairs: list[tuple[str, str]],
                    note: str = "") -> dict:
    name = name.strip()
    if not name or any(c in name for c in '\\/:*?"<>|'):
        raise ValueError("模板名不能为空，也不能带 \\ / : * ? \" < > |")
    target = TEMPLATES / name
    if target.exists():
        raise ValueError(f"模板目录已存在：{target}（先删掉或换个名字）")
    if not source.is_file():
        raise ValueError(f"源文件不存在：{source}")

    target.mkdir(parents=True)
    ext = source.suffix.lower()
    (target / f"source{ext}").write_bytes(source.read_bytes())

    # 划槽
    tpl = target / f"template{ext}"
    shutil.copyfile(source, tpl)
    if ext == ".docx":
        hits = _replace_docx(tpl, pairs)
    elif ext == ".xlsx":
        hits = _replace_xlsx(tpl, pairs)
    elif ext == ".pptx":
        hits = _replace_pptx(tpl, pairs)
    else:
        raise ValueError(f"不支持的格式：{ext}")
    if hits == 0:
        raise ValueError("一个都没替换成功：检查这些文字是否真的出现在文件里")

    # fields.json
    fields = []
    for i, (old, slot) in enumerate(pairs, 1):
        fields.append({
            "name": slot, "label": slot, "type": "string", "required": True,
            "example": old, "constraints": "按原件写法填写", "order": i,
        })
    meta = {
        "template": name, "version": 1,
        "created": __import__("datetime").date.today().isoformat(),
        "source": f"source{ext}", "working_copy": f"template{ext}",
        "output_pattern": f"{name}_用途_YYYYMMDD{ext}",
        "notes": note or "由编译向导生成；槽位来自用户指定的原文片段。",
        "fields": fields,
        "forbidden": [old for old, _ in pairs],
        "forbidden_note": "原件里的示例值，生成件里不该再出现。",
    }
    (target / "fields.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                        encoding="utf-8")

    # render.py（通用渲染器）
    shutil.copyfile(GENERIC_RENDER, target / "render.py")

    # spec.md
    stats = scan_file(source).get("stats", {})
    rows = "\n".join(f"| {slot} | {old} | string | 是 | 无 | 按原件写法 |" for old, slot in pairs)
    (target / "spec.md").write_text(f"""# {name}

```yaml
name: {name}
version: 1
created: {meta['created']}
source_file: source{ext}
source_origin: 历史真实文件
changelog:
  - v1 {meta['created']} 由编译向导从 {source.name} 生成
```

## 一、这是什么

| 项 | 内容 |
|---|---|
| 文档类型 | {ext.lstrip('.')} |
| 用途 | 待补充 |
| 使用场景 | 待补充 |
| 谁会看 | 待补充 |

## 二、固定内容

版式信息（自动读取）：{json.dumps(stats, ensure_ascii=False) if stats else "（未读取）"}

> 固定文字与版式请对照 `source{ext}` 核对后补写。

## 三、可变槽位

| 槽位名 | 原文示例 | 类型 | 必填 | 默认值 | 格式约束 |
|---|---|---|---|---|---|
{rows}

## 四、版式复现方案

方案 A 原位替换（复制 template{ext} 后替换 {{槽位}}），实现见同目录 `render.py`。

## 五、语气与文风

待补充（对照原件填写）。

## 六、自检清单

```powershell
python scripts/factory.py check {name} "<生成文件>"
```

- [ ] 必填槽位都填了
- [ ] 没有残留 {{{{占位符}}}}
- [ ] 示例值没漏进生成件
""", encoding="utf-8")

    # 基线
    proc = subprocess.run([sys.executable, str(VERIFY), "snapshot",
                           str(target / f"source{ext}"), str(BASELINES / f"{name}.json")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise ValueError("基线生成失败：" + (proc.stdout or "") + (proc.stderr or ""))

    base_path = BASELINES / f"{name}.json"
    try:
        data = json.loads(base_path.read_text(encoding="utf-8"))
        data["forbidden"] = sorted(set(data.get("forbidden", [])) | set(meta["forbidden"]))
        base_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

    # 原件只读
    try:
        import os
        os.chmod(target / f"source{ext}", 0o444)
    except Exception:
        pass

    return {
        "name": name,
        "dir": str(target.relative_to(ROOT)),
        "hits": hits,
        "slots": [slot for _, slot in pairs],
        "files": sorted(p.name for p in target.iterdir()),
        "baseline": f"data/baselines/{name}.json",
    }


# ---------------------------------------------------------------- CLI

def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]

    if cmd == "scan":
        if not rest:
            print("用法：compile.py scan <文件>", file=sys.stderr)
            return 2
        try:
            print(json.dumps(scan_file(Path(rest[0])), ensure_ascii=False, indent=2))
        except Exception as exc:
            print(f"扫描失败：{exc}", file=sys.stderr)
            return 1
        return 0

    if cmd == "create":
        ap = argparse.ArgumentParser()
        ap.add_argument("--name", required=True)
        ap.add_argument("--source", required=True)
        ap.add_argument("--pair", action="append", default=[], metavar="原文=槽位")
        ap.add_argument("--note", default="")
        args = ap.parse_args(rest)
        pairs = []
        for item in args.pair:
            if "=" not in item:
                print(f"--pair 需要 原文=槽位，收到 {item!r}", file=sys.stderr)
                return 2
            old, slot = item.split("=", 1)
            pairs.append((old.strip(), slot.strip()))
        if not pairs:
            print("至少要给一个 --pair", file=sys.stderr)
            return 2
        try:
            result = create_template(args.name, Path(args.source), pairs, args.note)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        except Exception as exc:
            print(f"编译失败：{exc}", file=sys.stderr)
            return 1
        return 0

    print(f"未知命令：{cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
