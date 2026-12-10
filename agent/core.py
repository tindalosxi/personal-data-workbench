#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档工厂 Agent 内核 —— 模型对话 + 工具执行 + 本地规则兜底。

设计原则
--------
1. 工具不重新实现一遍：全部转成对 scripts/factory.py、ingest.py、find.py 的子进程调用。
   CLI 是唯一事实来源，界面只是它的另一种输入方式。
2. 没有模型 key 也能用：走"本地规则模式"，把 `生成请假条 姓名=王五 部门=市场部`
   这类结构化句子直接执行，其余请求如实说明能做什么。
3. 模型只做"理解 + 选工具"，不做"编造"：所有数字、姓名、路径都从工具结果里来。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
PY = sys.executable
FACTORY = SCRIPTS / "factory.py"
FIND = SCRIPTS / "find.py"
INGEST = SCRIPTS / "ingest.py"
AGENTS_MD = ROOT / "AGENTS.md"
CONFIG = ROOT / "data" / "agent" / "config.json"
SESSIONS = ROOT / "data" / "agent" / "sessions"

TEMPLATE_HINT = {
    "请假条": "姓名 部门 事由 开始日期 结束日期",
    "报销单": "姓名 部门 事由 明细1_日期 明细1_类别 明细1_说明 明细1_金额",
    "周报": "姓名 部门 开始日期 结束日期 本周工作1 下周计划1",
    "项目汇报": "项目名 汇报人 部门 背景1 进展1 风险1",
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_templates",
            "description": "列出当前可用的文档模板（名称、类型、槽位数、必填数）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "template_fields",
            "description": "查看某个模板要填哪些字段、哪些必填、默认值是什么。生成前先调用它。",
            "parameters": {
                "type": "object",
                "properties": {"template": {"type": "string", "description": "模板名，如 请假条"}},
                "required": ["template"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_document",
            "description": (
                "按模板生成文档并自动跑结构校验。缺必填字段时返回退出码 3 和字段表，"
                "此时不要瞎猜值，把缺的字段列给用户一次问完。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "template": {"type": "string"},
                    "values": {
                        "type": "object",
                        "description": "字段名到值的映射；日期用 YYYY-MM-DD",
                        "additionalProperties": {"type": "string"},
                    },
                },
                "required": ["template", "values"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "在本地知识库里检索关键词，返回命中的片段、摘要路径与原文路径。查不到就如实说没有。",
            "parameters": {
                "type": "object",
                "properties": {"keyword": {"type": "string"}},
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ingest_inbox",
            "description": "把 data/inbox 里的文件批量入库（归档、三级摘要、切片、重建索引）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_outputs",
            "description": "列出已经生成的产出物文件（名称、大小、时间）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_document_from_rules",
            "description": ("没有现成模板、但用户给了排版规范时用它：把中文写作规范"
                            "（字体/字号/加粗/下划线/行距/缩进/对齐/目录/页码/插图位置）"
                            "渲染成 Word。要 Excel / PPT 就传 format=xlsx / pptx，并按下面结构写正文：\n"
                            "· xlsx：正文里放 Markdown 表格（含 | --- | 分隔行），可加 “## 表格数据”；\n"
                            "· pptx：“# 封面：标题|副标题”，然后 “## 幻灯片” 起头，每页用 “## 页标题” + “- 要点”。"),
            "parameters": {
                "type": "object",
                "properties": {
                    "rules_text": {"type": "string",
                                   "description": "完整的中文排版规范原文（含正文内容更好）"},
                    "rules_path": {"type": "string",
                                   "description": "规范文件相对路径（.md/.txt/.docx），二选一"},
                    "format": {"type": "string", "enum": ["docx", "xlsx", "pptx"],
                               "description": "输出格式：Word / Excel / PPT，默认 docx"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_profile",
            "description": "写入/更新用户档案（姓名、部门、单位全称等）。敏感项会被拒绝。",
            "parameters": {
                "type": "object",
                "properties": {
                    "fields": {"type": "object", "additionalProperties": {"type": "string"}}
                },
                "required": ["fields"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "use_skill",
            "description": "读取一个已启用技能的完整说明（SKILL.md）。当用户的任务匹配某个技能时先调用它。",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "技能名或目录名"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_favorites",
            "description": "列出收藏夹里保存的模板（用户认可的成品）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "use_favorite",
            "description": "读取某个收藏模板的说明与样本路径，用于复刻同类文档。",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
]


# ---------------------------------------------------------------- 配置

def load_config() -> dict:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    return {
        "base_url": cfg.get("base_url") or "https://api.deepseek.com/v1",
        "api_key": cfg.get("api_key") or "",
        "model": cfg.get("model") or "deepseek-chat",
        "temperature": cfg.get("temperature", 0.2),
    }


def save_config(patch: dict) -> dict:
    cfg = load_config()
    for k in ("base_url", "api_key", "model", "temperature"):
        if k in patch and patch[k] not in (None, ""):
            cfg[k] = patch[k]
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def online(cfg: dict | None = None) -> bool:
    cfg = cfg or load_config()
    return bool(cfg.get("api_key"))


# ---------------------------------------------------------------- 工具

def run_script(args: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        proc = subprocess.run([PY, *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              cwd=str(ROOT), timeout=timeout)
        return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return 1, f"命令超时（>{timeout}s）：{' '.join(args)}"
    except Exception as exc:
        return 1, f"命令失败：{type(exc).__name__}: {exc}"


def replace_readonly(path: Path) -> None:
    """产出物一般可写；万一被设了只读，写入前解除。"""
    try:
        if path.exists():
            import os
            os.chmod(path, 0o666)
    except Exception:
        pass


def tool_list_templates(_: dict) -> str:
    rc, out = run_script([str(FACTORY), "list"])
    return out or f"（无输出，退出码 {rc}）"


def tool_template_fields(args: dict) -> str:
    name = str(args.get("template", "")).strip()
    if not name:
        return "缺少 template 参数"
    rc, out = run_script([str(FACTORY), "ask", name])
    return out


def tool_generate(args: dict) -> str:
    name = str(args.get("template", "")).strip()
    values = args.get("values") or {}
    if not name:
        return "缺少 template 参数"
    if not isinstance(values, dict):
        return "values 必须是对象"
    cmd = [str(FACTORY), "new", name, "--explicit-only"]
    for k, v in values.items():
        if v in (None, ""):
            continue
        cmd += ["--set", f"{k}={v}"]
    rc, out = run_script(cmd, timeout=180)
    return f"[退出码 {rc}]\n{out}"


def _save_spec_sidecar(out_text: str, rules_text: str) -> None:
    """把这次生成用的规则存到 data/specs/<产出名>.json，收藏时就能原样复刻。"""
    m = re.search(r"已生成[：:]\s*(.+)", out_text)
    if not m:
        return
    try:
        produced = Path(m.group(1).strip().strip('"').strip("'"))
        specs = ROOT / "data" / "specs"
        specs.mkdir(parents=True, exist_ok=True)
        payload = {
            "output": str(produced).replace("\\", "/"),
            "rules": rules_text,
            "at": time.strftime("%Y-%m-%d %H:%M"),
        }
        (specs / f"{produced.stem}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def tool_make_from_rules(args: dict) -> str:
    """把写作规范直接渲染成 docx（没有模板时的出路）。"""
    rules_text = str(args.get("rules_text") or "")
    rules_path = str(args.get("rules_path") or "").strip()
    if not rules_text and not rules_path:
        return "需要 rules_text（规范原文）或 rules_path（规范文件路径）"
    cmd = [str(ROOT / "scripts" / "make_doc.py")]
    tmp = None
    # format 参数：把「目标格式」写进规则文本，否则 make_doc 只会出 Word
    fmt = str(args.get("format") or "").strip().lower()
    hint = {"xlsx": "目标格式：Excel 表格", "excel": "目标格式：Excel 表格",
            "pptx": "目标格式：PPT 幻灯片", "ppt": "目标格式：PPT 幻灯片"}.get(fmt)
    if hint and hint not in rules_text:
        rules_text = hint + "\n" + rules_text
    if rules_path:
        target = (ROOT / rules_path).resolve()
        if not str(target).startswith(str(ROOT.resolve())) or not target.is_file():
            return f"规范文件不存在：{rules_path}"
        cmd += ["--rules", str(target)]
        if not rules_text:
            try:
                rules_text = target.read_text(encoding="utf-8", errors="replace")
            except Exception:
                rules_text = ""
    else:
        import tempfile
        tmp = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8")
        tmp.write(rules_text)
        tmp.close()
        cmd += ["--rules", tmp.name]
    try:
        rc, out = run_script(cmd, timeout=180)
    finally:
        if tmp:
            try:
                Path(tmp.name).unlink()
            except Exception:
                pass
    if rc == 0 and rules_text.strip():
        _save_spec_sidecar(out, rules_text)
    return f"[退出码 {rc}]\n{out}"


def tool_search(args: dict) -> str:
    kw = str(args.get("keyword", "")).strip()
    if not kw:
        return "缺少 keyword 参数"
    # 先索引、命中不到自动下沉全文；--grep 打开后命中面更全，展示时再压缩
    rc, out = run_script([str(FIND), kw, "--grep"], timeout=60)
    return f"[退出码 {rc}]\n{out}"


def tool_ingest(_: dict) -> str:
    inbox = ROOT / "data" / "inbox"
    if not inbox.is_dir() or not any(p.is_file() for p in inbox.iterdir()):
        return "data/inbox 里没有文件。先把要入库的文件放进去。"
    rc, out = run_script([str(INGEST), str(inbox)], timeout=300)
    return f"[退出码 {rc}]\n{out}"


def tool_outputs(_: dict) -> str:
    base = ROOT / "data" / "outputs"
    files = sorted((p for p in base.rglob("*") if p.is_file()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return "还没有生成过文件。"
    lines = []
    for p in files[:40]:
        st = p.stat()
        lines.append(f"- {p.relative_to(ROOT)}　{st.st_size/1024:.1f} KB")
    return "\n".join(lines)


def tool_profile(args: dict) -> str:
    fields = args.get("fields") or {}
    if not isinstance(fields, dict) or not fields:
        return "缺少 fields"
    cmd = [str(FACTORY), "profile-set"]
    cmd += [f"{k}={v}" for k, v in fields.items()]
    rc, out = run_script(cmd)
    return f"[退出码 {rc}]\n{out}"


TOOL_IMPL = {
    "list_templates": tool_list_templates,
    "template_fields": tool_template_fields,
    "generate_document": tool_generate,
    "search_knowledge": tool_search,
    "ingest_inbox": tool_ingest,
    "list_outputs": tool_outputs,
    "make_document_from_rules": tool_make_from_rules,
    "set_profile": tool_profile,
}


def call_tool(name: str, args: dict) -> str:
    if name in plugin_tools():
        return run_plugin(name, args)
    impl = TOOL_IMPL.get(name)
    if impl is None:
        return f"未知工具：{name}"
    try:
        return impl(args)
    except Exception as exc:  # 工具炸了也要把原因带回给模型
        return f"工具执行失败：{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------- 技能
SKILLS_DIR = ROOT / "skills"
SKILL_STATE = ROOT / "data" / "agent" / "skills.json"


def _front_matter(text: str) -> tuple[dict, str]:
    meta: dict[str, str] = {}
    if not text.startswith("---"):
        return meta, text
    end = text.find("\n---", 3)
    if end < 0:
        return meta, text
    head = text[3:end]
    body = text[end + 4:]
    for line in head.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, body.lstrip("\n")


def _skill_state() -> dict:
    if not SKILL_STATE.is_file():
        return {}
    try:
        return json.loads(SKILL_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def list_skills() -> list[dict]:
    out: list[dict] = []
    if not SKILLS_DIR.is_dir():
        return out
    state = _skill_state()
    for d in sorted(SKILLS_DIR.iterdir()):
        if not d.is_dir():
            continue
        md = d / "SKILL.md"
        if not md.is_file():
            continue
        meta, body = _front_matter(md.read_text(encoding="utf-8", errors="replace"))
        sid = d.name
        out.append({
            "id": sid,
            "name": meta.get("name") or sid,
            "description": meta.get("description") or body.strip().splitlines()[0][:120] if body.strip() else "",
            "enabled": bool(state.get(sid, True)),
            "files": len(list(d.rglob("*"))),
            "chars": len(body),
        })
    return out


def skill_text(sid: str) -> str:
    md = SKILLS_DIR / str(sid).replace("..", "") / "SKILL.md"
    if not md.is_file():
        return ""
    return md.read_text(encoding="utf-8", errors="replace")


def skills_prompt() -> str:
    enabled = [s for s in list_skills() if s["enabled"]]
    if not enabled:
        return ""
    lines = ["", "## 已启用的技能（需要细节时调用 use_skill 读全文）"]
    for s in enabled:
        lines.append(f"- {s['name']}：{s['description']}")
    return "\n".join(lines)


def tool_use_skill(args: dict) -> str:
    name = str(args.get("name") or "").strip()
    for s in list_skills():
        if not s["enabled"]:
            continue
        if name in (s["id"], s["name"]):
            return skill_text(s["id"])[:12000] or "技能文件是空的"
    return f"没有这个技能（或未启用）：{name}"


TOOL_IMPL["use_skill"] = tool_use_skill


# ---------------------------------------------------------------- 插件（第三方工具）
PLUGINS_DIR = ROOT / "plugins"
PLUGIN_STATE = ROOT / "data" / "agent" / "plugins.json"


def _plugin_state() -> dict:
    if not PLUGIN_STATE.is_file():
        return {}
    try:
        return json.loads(PLUGIN_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def list_plugins() -> list[dict]:
    """plugins/<名>/plugin.json + 入口脚本，声明一个能被模型调用的工具。"""
    out: list[dict] = []
    if not PLUGINS_DIR.is_dir():
        return out
    state = _plugin_state()
    for d in sorted(PLUGINS_DIR.iterdir()):
        if not d.is_dir():
            continue
        meta_path = d / "plugin.json"
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        name = str(meta.get("name") or d.name)
        entry = str(meta.get("entry") or "tool.py")
        out.append({
            "id": d.name,
            "name": name,
            "description": str(meta.get("description") or ""),
            "entry": entry,
            "exists": (d / entry).is_file(),
            "enabled": bool(state.get(d.name, meta.get("enabled", True))),
            "params": meta.get("parameters") or {"type": "object", "properties": {}},
        })
    return out


def plugin_tools() -> dict[str, dict]:
    """启用中的插件：{工具名: 插件信息}。"""
    tools: dict[str, dict] = {}
    for p in list_plugins():
        if p["enabled"] and p["exists"]:
            tools[p["name"]] = p
    return tools


def plugin_schemas() -> list[dict]:
    return [{
        "type": "function",
        "function": {
            "name": p["name"],
            "description": (p["description"] or p["id"])[:300],
            "parameters": p["params"],
        },
    } for p in plugin_tools().values()]


def run_plugin(name: str, args: dict) -> str:
    """子进程跑插件：stdin 收 JSON，stdout 返回文本。超时或异常都把原因带回给模型。"""
    import subprocess

    p = plugin_tools().get(name)
    if not p:
        return f"插件未启用或不存在：{name}"
    script = PLUGINS_DIR / p["id"] / p["entry"]
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(args, ensure_ascii=False),
            capture_output=True, text=True, timeout=90,
            cwd=str(script.parent), encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return f"插件 {name} 超时（90 秒）"
    except Exception as exc:
        return f"插件 {name} 启动失败：{type(exc).__name__}: {exc}"
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return f"插件 {name} 退出码 {proc.returncode}\n{err[:600] or out[:600]}"
    return out[:8000] or "（插件没有输出）"


# ---------------------------------------------------------------- 收藏夹（模板）
FAV_DIR = ROOT / "data" / "favorites"


def list_favorites() -> list[dict]:
    out: list[dict] = []
    if not FAV_DIR.is_dir():
        return out
    for d in sorted(FAV_DIR.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        meta = d / "favorite.json"
        if not meta.is_file():
            continue
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
        except Exception:
            continue
        sample = next((p for p in d.iterdir() if p.name.startswith("sample")), None)
        out.append({
            "id": d.name,
            "name": info.get("name") or d.name,
            "kind": info.get("kind") or (sample.suffix.lstrip(".") if sample else ""),
            "note": info.get("note") or "",
            "source": info.get("source") or "",
            "created": info.get("created") or "",
            "sample": str(sample.relative_to(ROOT)).replace("\\", "/") if sample else "",
        })
    return out


def add_favorite(src_rel: str, name: str = "", note: str = "") -> dict:
    """把某次产出收进收藏夹：复制样本文件 + 记下说明。"""
    import shutil
    import time as _time

    src = (ROOT / src_rel).resolve()
    if not src.is_file() or ROOT not in src.parents:
        return {"ok": False, "error": "文件不存在或不在项目内"}
    kind = src.suffix.lstrip(".").lower() or "docx"
    if kind not in {"docx", "xlsx", "pptx", "pdf"}:
        return {"ok": False, "error": f"不支持收藏 {kind} 格式"}
    label = (name or src.stem).strip()[:60] or src.stem
    fid = re.sub(r"[^\w\u4e00-\u9fa5-]+", "-", label)[:48] or "favorite"
    dest = FAV_DIR / fid
    n = 2
    while dest.exists():
        dest = FAV_DIR / f"{fid}-{n}"
        n += 1
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest / f"sample{src.suffix}")

    # 如果这次产出带生成参数（data/specs/<名>.json），一起存进收藏夹，复刻才可能一模一样
    spec_copied = False
    spec_src = ROOT / "data" / "specs" / f"{src.stem}.json"
    if spec_src.is_file():
        try:
            shutil.copy2(spec_src, dest / "spec.json")
            spec_copied = True
        except Exception:
            spec_copied = False

    info = {
        "name": label,
        "kind": kind,
        "note": note.strip()[:500],
        "source": src_rel,
        "created": _time.strftime("%Y-%m-%d %H:%M"),
        "has_spec": spec_copied,
    }
    (dest / "favorite.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "favorite": info, "favorites": list_favorites()}


def delete_favorite(fid: str) -> dict:
    import shutil

    target = (FAV_DIR / str(fid)).resolve()
    if FAV_DIR.resolve() not in target.parents or not target.is_dir():
        return {"ok": False, "error": "收藏不存在"}
    shutil.rmtree(target)
    return {"ok": True, "favorites": list_favorites()}


def favorite_prompt() -> str:
    favs = list_favorites()
    if not favs:
        return ""
    lines = ["", "## 收藏夹里的模板（用户认可过的成品，要复刻时先 use_favorite 看细节）"]
    for f in favs[:20]:
        lines.append(f"- {f['name']}（{f['kind']}）：{f['note'] or '无说明'}")
    return "\n".join(lines)


def tool_list_favorites(args: dict) -> str:
    favs = list_favorites()
    if not favs:
        return "收藏夹是空的。"
    return "\n".join(f"- {f['name']}（{f['kind']}）{f['note']} · {f['created']}" for f in favs)


def tool_use_favorite(args: dict) -> str:
    name = str(args.get("name") or "").strip()
    for f in list_favorites():
        if name in (f["id"], f["name"]):
            text = ""
            if f.get("sample"):
                try:
                    sys.path.insert(0, str(ROOT / "scripts"))
                    import ingest  # type: ignore
                    text, _kind = ingest.read_any(ROOT / f["sample"])
                except Exception as exc:
                    text = f"（样本读取失败：{type(exc).__name__}: {exc}）"
            body = (text or "").strip()[:3000]

            # 有生成参数就用参数说话：调用 make_document_from_rules 复刻，版式才一致
            spec_text = ""
            spec_path = FAV_DIR / f["id"] / "spec.json"
            if spec_path.is_file():
                try:
                    spec = json.loads(spec_path.read_text(encoding="utf-8"))
                    rules = str(spec.get("rules") or "").strip()
                    if rules:
                        spec_text = ("\n\n这份收藏带生成参数，**优先用 make_document_from_rules 复刻**："
                                     "把下面 rules_text 原样传进去（只替换正文内容），版式就会完全一致。\n"
                                     f"```\n{rules[:2500]}\n```")
                except Exception:
                    spec_text = ""

            return (f"收藏：{f['name']}（{f['kind']}）\n说明：{f['note'] or '无'}\n"
                    f"样本文件：{f['sample']}\n\n"
                    f"样本正文（前 3000 字，用来对齐措辞）：\n{body or '（读不出正文）'}"
                    f"{spec_text}\n\n"
                    "复刻时照着这份的版式和字段来，不要改动样本文件本身。")
    return f"收藏夹里没有：{name}"


TOOL_IMPL["list_favorites"] = tool_list_favorites
TOOL_IMPL["use_favorite"] = tool_use_favorite


# ---------------------------------------------------------------- 提示词

def system_prompt() -> str:
    rules = ""
    if AGENTS_MD.is_file():
        rules = AGENTS_MD.read_text(encoding="utf-8")[:6500]
    return (
        "你是一个运行在本地聊天界面里的文档工厂 agent。用户用中文和你说话，你用中文回答。\n\n"
        "## 你的工作方式\n"
        "1. 用户要生成文档时：先 list_templates / template_fields 看字段，再用 generate_document 生成；"
        "缺必填字段时工具会返回退出码 3 和字段表——**不要编造值**，把缺口整理成一张表一次问完。\n"
        "2. 用户问库里的事：用 search_knowledge，只引用返回的片段，查不到就说库里没有。\n"
        "3. 用户说入库：用 ingest_inbox。\n"
        "4. 用户问生成过什么：用 list_outputs。\n"
        "5. 用户直接说格式要求（黑体二号、行距 28 磅、要有目录…），或者上传了一份 md/文本规范：\n"
        "   **直接用 make_document_from_rules**（rules_text 传他说的规则或文件内容），不要再让他“先去编译模板”。\n"
        "   把识别到的规则清单和生成路径一起给用户，没识别到的要明说。\n"
        "6. 用户说“按收藏夹里的 XX 做”“跟上次那个一样”：先 use_favorite 读样本说明，再按它的版式生成，\n"
        "   不要凭空另起一套格式。收藏夹里有就直接复刻，没有就说明并给替代方案。\n"
        "7. generate_document / make_document_from_rules 返回退出码 0 才算成功；不是 0 就把 FAIL 原因说清楚，不要说“已完成”。\n\n"
        "## 回答风格\n"
        "- 直接给结果，不铺垫、不复述问题。\n"
        "- 生成成功后给：文件路径、用了哪个模板、填了哪些字段、哪些是默认值/自动计算。\n"
        "- 简洁，一次说清；必要时用短列表，不要长篇大论。\n\n"
        "## 项目规则（来自项目 AGENTS.md，优先遵守）\n" + rules + skills_prompt() + favorite_prompt()
    )


# ---------------------------------------------------------------- 模型调用

def _post_json(url: str, headers: dict, payload: dict, timeout: int = 120) -> dict:
    import urllib.error
    import urllib.request

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:800]
        raise RuntimeError(f"模型接口 HTTP {exc.code}：{body}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"连不上模型接口：{exc.reason}") from None


def _curl_fallback(url: str, body: bytes, cfg: dict, handle_line) -> bool:
    """用系统 curl 重放这次流式请求（应对某些中转节点拒 Python TLS 指纹）。"""
    import os
    import shutil
    import subprocess
    import tempfile

    curl = shutil.which("curl")
    if not curl:
        return False
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        cmd = [
            curl, "-sS", "-N", "--max-time", "300", "-X", "POST", url,
            "-H", "Content-Type: application/json",
            "-H", f"Authorization: Bearer {cfg['api_key']}",
            "-H", "Accept: text/event-stream",
            "--data-binary", "@" + tmp,
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        seen = 0
        for raw in proc.stdout or []:
            seen += 1
            handle_line(raw.decode("utf-8", errors="replace"))
        proc.wait(timeout=30)
        return seen > 0
    except Exception:
        return False
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def chat_stream(messages: list[dict], cfg: dict, on_text) -> dict:
    """流式调用模型：文本边到边推，工具调用边拼。返回 {content, tool_calls, usage}。"""
    import urllib.error
    import urllib.request

    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    # 没有启用的技能时，不把 use_skill 暴露给模型，省得它白调一次
    has_skill = any(s["enabled"] for s in list_skills())
    tools = [t for t in TOOLS
             if t.get("function", {}).get("name") != "use_skill" or has_skill]
    tools = tools + plugin_schemas()
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": cfg.get("temperature", 0.2),
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {cfg['api_key']}",
                 "Accept": "text/event-stream"},
    )

    parts: list[str] = []
    calls: dict[int, dict] = {}
    usage = None
    finish = ""

    def handle_line(line: str) -> None:
        nonlocal usage, finish
        line = line.strip()
        if not line or not line.startswith("data:"):
            return
        body = line[5:].strip()
        if body == "[DONE]":
            return
        try:
            obj = json.loads(body)
        except Exception:
            return
        if obj.get("usage"):
            usage = obj["usage"]
        for ch in obj.get("choices") or []:
            if ch.get("finish_reason"):
                finish = ch["finish_reason"]
            delta = ch.get("delta") or {}
            txt = delta.get("content")
            if txt:
                parts.append(txt)
                on_text(txt)
            for tc in delta.get("tool_calls") or []:
                i = tc.get("index", 0)
                slot = calls.setdefault(i, {"id": "", "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] = fn["name"]      # 名字一次给全，不拼
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]

    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            for raw in resp:
                handle_line(raw.decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:800]
        raise RuntimeError(f"模型接口 HTTP {exc.code}：{detail}") from None
    except (urllib.error.URLError, OSError) as exc:
        # 有些中转站的边缘节点会拒掉 Python 的 TLS 指纹（curl 却能连），
        # 这类情况退回系统 curl 再试一次，避免整轮对话直接失败。
        if not _curl_fallback(url, data, cfg, handle_line):
            raise RuntimeError(f"连不上模型接口：{exc}") from None

    tool_calls = []
    for i in sorted(calls):
        c = calls[i]
        if c["name"]:
            tool_calls.append({
                "id": c["id"] or f"call_{i}",
                "type": "function",
                "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
            })
    return {"content": "".join(parts), "tool_calls": tool_calls, "usage": usage,
            "finish": finish}


FORMAT_SCHEMA_HINT = """你是排版规范解析器。看图片里的文档（或文档截图），输出一个 JSON，描述它的排版规则。
只输出 JSON，不要解释。字段：
{
  "page": {"size": "A4|16K", "orientation": "portrait|landscape", "margins_cm": {"top":3.7,"bottom":3.5,"left":2.8,"right":2.6}},
  "styles": {
    "title": {"font":"黑体","size":22,"bold":true,"align":"center"},
    "h1": {"font":"黑体","size":16,"bold":true},
    "h2": {"font":"黑体","size":14,"bold":true},
    "body": {"font":"仿宋_GB2312","size":16,"line_spacing":28,"first_line_indent_chars":2,"align":"justify"}
  },
  "toc": {"enabled": true},
  "footer": {"page_number": true, "align": "center"},
  "confidence": {"font": "high|medium|low", "size": "...", "reason": "为什么不确定"}
}
规则：
- 只能写你能从图上判断的；字体分不清就给常见公文字体并标 confidence=low。
- 字号只能估，按版面比例推断，标注 low。
- 不要编造页边距的精确小数；估不出就用 2.54/2.54/3.17/3.17 并标 low。
"""


def describe_format(image_path: Path, cfg: dict) -> dict:
    """让视觉模型看一张文档图片，返回排版 spec + 置信度。"""
    import base64
    import urllib.parse

    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
            "webp": "image/webp", "gif": "image/gif"}.get(image_path.suffix.lstrip(".").lower())
    if not mime:
        raise RuntimeError("图片格式不支持（png/jpg/webp/gif）")
    raw = base64.b64encode(image_path.read_bytes()).decode("ascii")
    data_url = f"data:{mime};base64,{raw}"

    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": FORMAT_SCHEMA_HINT},
            {"role": "user", "content": [
                {"type": "text", "text": "这张图是文档的版式，请给出排版 JSON。"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]},
        ],
        "temperature": 0,
        "max_tokens": 1200,
    }
    resp = _post_json(cfg["base_url"].rstrip("/") + "/chat/completions",
                      {"Content-Type": "application/json",
                       "Authorization": f"Bearer {cfg['api_key']}"},
                      payload, timeout=90)
    content = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    text = content.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError("模型没有返回 JSON：" + text[:200])
    return json.loads(m.group(0))
    if not usage:
        return
    total = session.setdefault("usage", {"prompt": 0, "completion": 0, "total": 0})
    total["prompt"] += int(usage.get("prompt_tokens") or 0)
    total["completion"] += int(usage.get("completion_tokens") or 0)
    total["total"] += int(usage.get("total_tokens") or 0)


# ---------------------------------------------------------------- 本地规则兜底

HELP_TEXT = """我是这个项目的文档工厂 agent，现在处于**本地模式**（还没配模型 key）。

本地模式下我能直接执行这些结构化指令：

- `生成请假条 姓名=王五 部门=市场部 事由=家中有事 开始日期=2027-03-02 结束日期=2027-03-04`
- `生成报销单 …` / `生成周报 …` / `生成项目汇报 …`（参数见 `模板 请假条`）
- `模板` —— 列出所有模板
- `模板 请假条` —— 看这个模板要填什么
- `查 年假` —— 在知识库里检索
- `入库` —— 把 data/inbox 里的文件批量入库
- `产出` —— 看已经生成的文档

想要自然语言随便说（比如"帮我写个请假条，下周三到周五"），
点右上角齿轮填上模型 key 和地址即可切换到对话模式（支持 OpenAI 兼容接口）。"""


FIELD_PAIR = re.compile(r"""([\u4e00-\u9fa5A-Za-z_][\u4e00-\u9fa5A-Za-z0-9_]*)\s*=\s*("[^"]*"|'[^']*'|[^\s，,；;]+)""")


def parse_kv(text: str) -> dict[str, str]:
    pairs = {}
    for m in FIELD_PAIR.finditer(text):
        key, val = m.group(1), m.group(2).strip("\"'")
        pairs[key] = val
    return pairs


def summarize_generate(out: str) -> str:
    """把 factory new 的长输出压成一眼能读的三行，细节留在工具卡片里。"""
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    path = next((l for l in lines if l.startswith("已生成")), "")
    if "结论：通过" in out:
        verdict = "结构校验通过（verify.py 退出码 0）"
    elif "校验：未通过" in out or "不通过" in out:
        verdict = "结构校验**未通过**，这份不能交付：\n\n" + "\n".join(
            l for l in lines if l.startswith("[FAIL]"))[:800]
    elif "缺少必填字段" in out or "还缺这几项" in out:
        verdict = "缺必填字段，需要你补：\n\n" + out
        return verdict
    elif path and "校验：未执行" in out:
        verdict = "已生成，未执行结构校验。"
    else:
        return "生成未完成。\n\n" + out
    auto = next((l for l in lines if l.startswith("默认/预填值")), "")
    layout_notes = [line for line in lines if line.startswith("版式复核：")]
    return "\n".join(x for x in [path, verdict, *layout_notes, auto] if x) + "\n\n完整体验报告在上面的工具卡片里。"


def summarize_search(out: str, keyword: str) -> str:
    """把检索结果压成"命中几处 + 每份文件一行 + 一句片段"，不整段糊给用户。"""
    body = out.replace("[退出码 0]\n", "", 1).strip()
    if "库里没有" in body or not body:
        return body or f"库里没有命中「{keyword}」。"
    head = body.splitlines()[0]
    items, seen = [], set()
    title, snip = "", ""
    for line in body.splitlines()[1:]:
        s = line.strip()
        if s.startswith("[") and "]" in s:
            title, snip = s, ""
        elif s.startswith("…") and title and not snip:
            snip = s[:90]
        elif s.startswith("原文：") and title and s not in seen:
            seen.add(s)
            item = f"- **{title}**　`{s[3:].strip()}`"
            if snip:
                item += f"\n  - {snip}"
            items.append(item)
    top = "\n".join(items[:5])
    more = (f"\n\n还有 {len(items) - 5} 份，完整列表见上面的工具卡片。"
            if len(items) > 5 else "")
    return f"{head}\n\n{top}{more}" if items else body


def match_template(text: str) -> str | None:
    for name in ("请假条", "报销单", "周报", "项目汇报"):
        if name in text:
            return name
    return None


def route_offline(message: str) -> tuple[str, list[dict]]:
    """返回 (回答文本, 工具执行记录)。不猜值，只执行明确指令。"""
    text = message.strip()
    tools: list[dict] = []
    low = text.lower()

    if not text or low in {"help", "帮助", "?", "？", "你能做什么"}:
        return HELP_TEXT, tools

    if low in {"模板", "模板列表", "list"} or text in {"有哪些模板", "模板有哪些"}:
        out = tool_list_templates({})
        tools.append({"name": "list_templates", "args": {}, "result": out})
        return "当前可用的模板：\n\n" + out, tools

    # 离线也能看的清单：收藏夹 / 技能 / 插件 / 历史
    if low in {"收藏", "收藏夹", "favorites"} or text in {"有哪些收藏", "我的收藏"}:
        out = tool_list_favorites({})
        tools.append({"name": "list_favorites", "args": {}, "result": out})
        return "收藏夹里的模板：\n\n" + out, tools

    if low in {"技能", "skills"} or text in {"有哪些技能", "技能列表"}:
        rows = list_skills()
        out = "\n".join(f"- {s['name']}（{'启用' if s['enabled'] else '停用'}）：{s['description']}" for s in rows) \
            or "还没装技能。"
        return "已装的技能：\n\n" + out, tools

    if low in {"插件", "plugins"} or text in {"有哪些插件", "插件列表"}:
        rows = list_plugins()
        out = "\n".join(f"- {p['name']}（{'启用' if p['enabled'] else '停用'}）：{p['description']}" for p in rows) \
            or "还没装插件。"
        return "已装的插件：\n\n" + out, tools

    if low in {"历史", "产出", "记录"} or text in {"看历史生成记录", "生成过什么"}:
        out = tool_outputs({})
        tools.append({"name": "list_outputs", "args": {}, "result": out})
        return "最近生成的文档：\n\n" + out, tools

    if text.startswith("模板 ") or text.startswith("模板:"):
        name = text[3:].strip() if text.startswith("模板 ") else text[5:].strip()
        tpl = match_template(name) or name
        out = tool_template_fields({"template": tpl})
        tools.append({"name": "template_fields", "args": {"template": tpl}, "result": out})
        return f"「{tpl}」的字段：\n\n{out}", tools

    if text.startswith("查 ") or text.startswith("搜索 ") or text.startswith("查:"):
        kw = text.split(maxsplit=1)[1].strip() if " " in text else text[2:].strip()
        out = tool_search({"keyword": kw})
        tools.append({"name": "search_knowledge", "args": {"keyword": kw}, "result": out})
        return summarize_search(out, kw), tools

    if low in {"入库", "ingest"}:
        out = tool_ingest({})
        tools.append({"name": "ingest_inbox", "args": {}, "result": out})
        return out, tools

    if low in {"产出", "产出物", "outputs"} or text in {"生成了什么", "有哪些产出"}:
        out = tool_outputs({})
        tools.append({"name": "list_outputs", "args": {}, "result": out})
        return "已生成的产出物：\n\n" + out, tools

    tpl = match_template(text)
    if tpl and ("生成" in text or "写" in text or "做" in text):
        command = re.fullmatch(r"(?:生成|写|做)\s*" + re.escape(tpl) + r"\s+(.+)", text)
        fields = command.group(1) if command else ""
        if not fields or FIELD_PAIR.sub("", fields).strip(" \t，,；;"):
            return ("本地模式下，请在新对话选择模板并填写表单，"
                    f"或发送「生成{tpl} 字段=值」。历史值需要在表单中主动带入。"), tools
        values = parse_kv(fields)
        out = tool_generate({"template": tpl, "values": values})
        tools.append({"name": "generate_document",
                      "args": {"template": tpl, "values": values}, "result": out})
        return summarize_generate(out), tools

    return HELP_TEXT, tools


# ---------------------------------------------------------------- 对话主循环

def _estimate_tokens(msgs: list[dict]) -> int:
    """粗估 token：中文约 1.6 字/token，英文约 4 字符/token，取中间值。"""
    chars = 0
    for m in msgs:
        content = m.get("content")
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    chars += len(str(part.get("text") or ""))
                    if part.get("type") == "image_url":
                        chars += 1200   # 一张图按固定量算
    return int(chars / 2.2) + len(msgs) * 4


def compact_llm(session: dict, keep_turns: int = 8, budget: int = 90000) -> dict:
    """上下文超预算时压掉早期细节：保留 system + 最近若干轮原文，更早的压成一行。

    只压「给模型看的」llm 列表，不动 display（界面历史仍然完整）。
    """
    llm = session.get("llm") or []
    if len(llm) <= keep_turns * 2 + 2:
        return {"compacted": 0, "tokens": _estimate_tokens(llm)}
    if _estimate_tokens(llm) <= budget:
        return {"compacted": 0, "tokens": _estimate_tokens(llm)}

    # 找切口：从尾部往前数，保留完整的对话轮（user 消息为界）
    cut = len(llm)
    turns = 0
    for i in range(len(llm) - 1, -1, -1):
        if llm[i].get("role") == "user":
            turns += 1
            if turns > keep_turns:
                cut = i + 1
                break
    old, recent = llm[:cut], llm[cut:]
    if not old:
        return {"compacted": 0, "tokens": _estimate_tokens(llm)}

    lines = []
    for m in old:
        role = {"user": "用户", "assistant": "助手", "tool": "工具"}.get(m.get("role"), m.get("role", ""))
        text = m.get("content")
        if isinstance(text, list):
            text = " ".join(str(p.get("text") or "") for p in text if isinstance(p, dict))
        text = str(text or "").replace("\n", " ").strip()
        if not text:
            continue
        lines.append(f"- {role}：{text[:140]}")
    summary = ("## 前情摘要（早期对话已压缩，原文不再发送）\n" + "\n".join(lines))[:6000]
    compacted = [{"role": "user", "content": summary},
                 {"role": "assistant", "content": "收到，我已记住前情，继续。"}] + recent
    session["llm"] = compacted
    session["compacted"] = int(session.get("compacted") or 0) + len(old)
    return {"compacted": len(old), "tokens": _estimate_tokens(compacted)}


def build_context(session: dict) -> list[dict]:
    compact_llm(session)
    msgs = [{"role": "system", "content": system_prompt()}]
    for m in session.get("llm", []):
        msgs.append(m)
    return msgs


# ---------------------------------------------------------------- 图片

def image_to_data_url(rel_path: str) -> str | None:
    """把项目内的图片读成 data URL，喂给支持视觉的模型。"""
    import base64
    import mimetypes

    p = (ROOT / rel_path).resolve()
    if not str(p).startswith(str(ROOT.resolve())) or not p.is_file():
        return None
    mime = mimetypes.guess_type(str(p))[0] or "image/png"
    data = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def user_content(text: str, images: list[dict] | None) -> str | list[dict]:
    """有图片时按 OpenAI 兼容的多模态格式构造 content。"""
    if not images:
        return text
    parts: list[dict] = [{"type": "text", "text": text or "（只发了图片）"}]
    for img in images:
        url = image_to_data_url(img.get("path", ""))
        if url:
            parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts if len(parts) > 1 else text


def friendly_error(raw: str) -> str:
    """把接口报错翻译成用户能行动的说法。"""
    low = raw.lower()
    if "401" in raw or "403" in raw or "invalid api key" in low or "unauthorized" in low:
        return "模型调用失败：API Key 无效或没权限。打开右上角齿轮重新填一次（注意别把 key 末尾的空格带进去）。"
    if "429" in raw or "rate limit" in low or "quota" in low:
        return "模型调用失败：触发了限流或额度用尽。等一会儿再发，或换一个模型/额度。"
    if "404" in raw:
        return "模型调用失败：接口地址或模型名不对，检查设置里的 Base URL 和模型名。"
    if "400" in raw:
        return f"模型调用失败：请求被拒（多半是模型不支持当前输入，例如图片）。\n原始信息：{raw[:300]}"
    if any(k in raw for k in ("500", "502", "503", "504")):
        return "模型调用失败：对方服务端出错，已试过重试。稍后再发一次。"
    if "连不上" in raw or "timed out" in low or "timeout" in low:
        return "模型调用失败：连不上接口或超时。检查网络/代理，或确认 Base URL 能不能在浏览器里打开。"
    if any(k in low for k in ("connection refused", "connectionreset", "connection reset", "econnrefused")):
        return "模型调用失败：连接被拒绝。确认接口地址端口对不对，或者中转站是不是挂了。"
    if any(k in low for k in ("getaddrinfo", "name or service not known", "nodename nor servname", "dns")):
        return "模型调用失败：域名解析不了。检查地址拼写，或本机 DNS/代理设置。"
    if any(k in low for k in ("certificate", "ssl", "tls")):
        return "模型调用失败：TLS/证书握手失败。换个网络或代理试试；本程序会自动用系统 curl 重试一次。"
    if "empty response" in low or "no content" in low:
        return "模型这次没有返回内容（中转站可能超时或空响应）。再发一次，或换个模型试试。"
    return f"模型调用失败：{raw[:400]}"


def add_usage(session: dict, usage: dict | None) -> None:
    """累计本会话的 token 用量（含缓存命中）。"""
    if not usage:
        return
    u = session.setdefault("usage", {"prompt": 0, "completion": 0, "total": 0,
                                     "cached": 0, "requests": 0})
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    total = int(usage.get("total_tokens") or (prompt + completion))
    cached = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")
              or usage.get("cached_tokens") or 0)
    u["prompt"] = u.get("prompt", 0) + prompt
    u["completion"] = u.get("completion", 0) + completion
    u["total"] = u.get("total", 0) + total
    u["cached"] = u.get("cached", 0) + int(cached)
    u["requests"] = u.get("requests", 0) + 1


def usage_snapshot(session: dict, window: int = 128000, pending_round: int = 0) -> dict:
    """给前端的用量快照：轮次、步数、速率、缓存命中、上下文占比。"""
    u = session.get("usage") or {}
    last = u.get("last") or {}
    prompt = int(u.get("prompt") or 0)
    cached = int(u.get("cached") or 0)
    rounds = len([m for m in session.get("display", []) if m.get("role") == "user"]) + pending_round
    steps = int(u.get("steps") or 0)
    return {
        "prompt": prompt,
        "completion": int(u.get("completion") or 0),
        "total": int(u.get("total") or 0),
        "cached": cached,
        "cache_rate": round(cached / prompt * 100) if prompt else 0,
        "rounds": rounds,
        "steps": steps,
        "tps": last.get("tps") or 0,
        "seconds": last.get("seconds") or 0,
        "context": prompt,
        "window": window,
        "percent": min(100, round(prompt / window * 100)) if window else 0,
        "compacted": int(session.get("compacted") or 0),
    }


def run_turn(session: dict, user_text: str, images: list[dict] | None, emit,
             extra: str = "", files: list[dict] | None = None) -> None:
    """emit(event: dict) 负责把过程推给前端。images: [{path, name}]"""
    cfg = load_config()
    images = images or []
    files = files or []
    llm = session.setdefault("llm", [])

    # 附件正文拼在用户消息后面，只给模型看；气泡里仍显示原话 + 文件标签
    turn_t0 = time.time()
    completion_before = int((session.get("usage") or {}).get("completion") or 0)
    model_text = user_text
    if extra:
        model_text = (user_text + "\n\n[用户附带的文件内容]\n" + extra).strip()

    # 会话标题：第一次说话时用这句话命名（之后可由用户重命名）
    if not session.get("title") or session["title"] == "新会话":
        session["title"] = (user_text.strip() or ("附件消息" if (images or files) else "新会话"))[:24]

    if not online(cfg):
        text, tools = route_offline(user_text)
        for t in tools:
            emit({"type": "tool", "name": t["name"], "args": t["args"], "result": t["result"]})
        if images:
            if not tools and text == HELP_TEXT:
                text = (f"已收到 {len(images)} 张图片，存在 `data/agent/uploads/` 下，"
                        "消息里可以直接看缩略图。\n\n"
                        "本地规则模式不做图像识别——**配上支持视觉的模型 key，我就能看图回答**"
                        "（右上角齿轮，OpenAI 兼容接口）。")
            else:
                text = (f"（已附 {len(images)} 张图片，存在 `data/agent/uploads/`；"
                        "本地模式不做图像识别）\n\n" + text)
        if files:
            names = "、".join(str(f.get("name") or "文件") for f in files[:3])
            note = (f"已收到 {len(files)} 个文件（{names}）。\n\n"
                    "本地规则模式不解析附件正文——**配上模型 key 后我会先读文件内容再回答**，"
                    "也可以直接把文件放进 `data/inbox/` 让我入库。\n\n")
            text = note + text
        emit({"type": "delta", "text": text})
        llm.append({"role": "assistant", "content": text})
        session.setdefault("display", []).append(
            {"role": "user", "text": user_text, "images": images, "files": files})
        session["display"].append({"role": "assistant", "text": text, "tools": tools})
        emit({"type": "usage", "usage": usage_snapshot(session)})
        return

    llm.append({"role": "user", "content": user_content(model_text, images)})
    user_saved = False
    turn_tools: list[dict] = []
    seen_calls: dict[str, str] = {}   # 同一轮里重复调用直接复用结果，防止模型死循环

    for _ in range(8):
        streamed: list[str] = []
        retried = False
        while True:
            try:
                result = chat_stream(build_context(session), cfg,
                                     lambda t: (streamed.append(t), emit({"type": "delta", "text": t})))
                break
            except RuntimeError as exc:
                if images and "HTTP 4" in str(exc):
                    # 该模型不接受图片输入：去掉图片重试一次，并如实告知
                    for m in reversed(llm):
                        if m.get("role") == "user" and isinstance(m.get("content"), list):
                            m["content"] = user_text or "（图片已上传，但当前模型不支持图像输入）"
                            break
                    emit({"type": "delta", "text": "当前模型不接受图片输入，这次只用文字。"
                          "（图片已保存并在消息里可见。）\n\n"})
                    images = []
                    result = None
                    break
                transient = any(k in str(exc) for k in ("429", "500", "502", "503", "504", "连不上"))
                if transient and not retried and not streamed:
                    retried = True
                    emit({"type": "retry", "seconds": 2})
                    time.sleep(2)
                    continue
                msg = "\n\n" + friendly_error(str(exc)) if streamed else friendly_error(str(exc))
                emit({"type": "delta", "text": msg})
                session.setdefault("display", []).append({"role": "user", "text": user_text,
                                                           "images": images, "files": files,
                                                           "ts": time.time()})
                session["display"].append({"role": "assistant", "text": "".join(streamed) + msg,
                                            "tools": [], "ts": time.time()})
                return
        if result is None:
            continue

        # 空响应（既没正文也没工具调用）：多半是中转站超时，重试一次
        if not (result.get("content") or "").strip() and not result["tool_calls"]:
            if not retried:
                retried = True
                emit({"type": "retry", "seconds": 1})
                time.sleep(1)
                continue
            msg = ("模型这次没有返回内容（中转站可能超时或空响应）。"
                   "可以点这条回答下的「重新生成」再试一次。")
            emit({"type": "delta", "text": msg})
            session.setdefault("display", []).append({"role": "user", "text": user_text,
                                                       "images": images, "files": files,
                                                       "ts": time.time()})
            session["display"].append({"role": "assistant", "text": msg,
                                        "tools": [], "ts": time.time()})
            emit({"type": "usage", "usage": usage_snapshot(session)})
            return

        add_usage(session, result.get("usage"))
        emit({"type": "usage", "usage": usage_snapshot(session, pending_round=0 if user_saved else 1)})

        if result["tool_calls"]:
            llm.append({"role": "assistant", "content": result["content"] or None,
                        "tool_calls": result["tool_calls"]})
            for tc in result["tool_calls"]:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    args = {}
                _t0 = time.time()
                emit({"type": "tool_start", "name": name})
                sig = name + "|" + json.dumps(args, ensure_ascii=False, sort_keys=True)
                if sig in seen_calls:
                    result_text = ("（这一步刚才已经做过，结果同上，不要重复调用）\n"
                                   + seen_calls[sig][:3000])
                else:
                    result_text = call_tool(name, args)
                    seen_calls[sig] = result_text
                _ms = int((time.time() - _t0) * 1000)
                _u = session.setdefault("usage", {"prompt": 0, "completion": 0,
                                                  "total": 0, "cached": 0,
                                                  "requests": 0})
                _u["steps"] = int(_u.get("steps") or 0) + 1
                emit({"type": "tool", "name": name, "args": args, "result": result_text,
                      "ms": _ms})
                turn_tools.append({"name": name, "args": args, "result": result_text,
                                   "ms": _ms})
                llm.append({"role": "tool", "tool_call_id": tc.get("id", ""),
                            "content": result_text[:6000]})
            if not user_saved:
                session.setdefault("display", []).append({"role": "user", "text": user_text,
                                                           "images": images, "files": files,
                                                           "ts": time.time()})
                user_saved = True
            user_text = ""  # 只记一次用户消息
            emit({"type": "usage", "usage": usage_snapshot(session)})
            continue

        text = result["content"] or "（模型没有返回内容）"
        if not result["content"]:
            emit({"type": "delta", "text": text})
        if result.get("finish") == "length":
            tail = ("\n\n（回答达到输出上限被截断，已有内容都保留。"
                    "回「继续」我就接着写。）")
            text += tail
            emit({"type": "delta", "text": tail})
        llm.append({"role": "assistant", "content": text})
        if not user_saved:
            session.setdefault("display", []).append({"role": "user", "text": user_text,
                                                       "images": images, "files": files,
                                                       "ts": time.time()})
        session.setdefault("display", []).append({"role": "assistant", "text": text,
                                                   "tools": turn_tools, "ts": time.time()})
        # 本轮速率：只算模型产出的 token，不含等待时间
        seconds = max(0.1, time.time() - turn_t0)
        completion_now = int((session.get("usage") or {}).get("completion") or 0)
        tps = max(0, round((completion_now - completion_before) / seconds))
        session.setdefault("usage", {})["last"] = {"seconds": round(seconds, 1), "tps": tps}
        emit({"type": "usage", "usage": usage_snapshot(session)})
        return

    msg = "工具调用轮次超限（5 轮），先停在这里。你可以把问题拆小一点再试。"
    emit({"type": "delta", "text": msg})
    session.setdefault("display", []).append({"role": "assistant", "text": msg,
                                               "tools": [], "ts": time.time()})
