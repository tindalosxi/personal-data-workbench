#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档工厂 Agent · 本地 Web 服务。

启动：python agent/server.py [--port 8765] [--no-browser]
界面：http://127.0.0.1:8765

只监听 127.0.0.1，不对局域网暴露；模型 key 存在 data/agent/config.json（不进 git）。
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import mimetypes
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import core

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
VERSION = "1.0.0"   # 语义版本：界面底部与 /api/version 都会显示
SESSIONS = ROOT / "data" / "agent" / "sessions"
SESSIONS.mkdir(parents=True, exist_ok=True)
_TEMPLATE_GENERATION_LOCK = threading.Lock()
_LAYOUT_REVIEW_LOCK = threading.Lock()
_LAYOUT_IMAGE_LOCK = threading.Lock()


def _template_result(output: str) -> dict:
    prefix = "已生成："
    lines = output.splitlines()
    generated = next((line[len(prefix):].strip() for line in lines if line.startswith(prefix)), "")
    path = Path(generated).resolve() if generated else None
    if path is None or not path.is_file() or (ROOT / "data" / "outputs").resolve() not in path.parents:
        detail = next((line for line in lines if line.startswith("生成失败：")), "")
        return {"error": detail or "未生成文档。请检查必填字段和日期、数字格式后重试。"}
    verification = ("passed" if "校验：通过（verify.py 退出码 0）" in lines else
                    "failed" if any(line.startswith("校验：未通过") for line in lines) else "skipped")
    return {"file": {"name": path.name, "path": path.relative_to(ROOT).as_posix(),
                     "size": round(path.stat().st_size / 1024, 1)},
            "verification": verification,
            "issues": [line for line in lines if line.startswith(("[FAIL]", "版式复核："))]}


def _normalize_base(raw: str) -> str:
    """把用户填的地址补成 OpenAI 兼容的 base（自动补 /v1）。"""
    base = str(raw or "").strip().rstrip("/")
    if not base:
        return ""
    if not re.match(r"^https?://", base, re.I):
        base = "https://" + base
    if re.search(r"/v\d+[a-z0-9]*$", base, re.I) or base.endswith("/chat/completions"):
        return base
    return base + "/v1"


# 常见供应商：base 地址 + 官方没提供 /models 时的内置清单（写住当前主力型号）
PROVIDERS = [
    {"id": "custom", "name": "自定义 / 中转站（OpenAI 兼容）", "base": "", "models": [],
     "hint": "填中转站地址即可，例如 https://xxx.com 或 https://xxx.com/v1"},
    {"id": "deepseek", "name": "DeepSeek 官方", "base": "https://api.deepseek.com/v1",
     "models": ["deepseek-chat", "deepseek-reasoner"]},
    {"id": "openai", "name": "OpenAI 官方", "base": "https://api.openai.com/v1",
     "models": ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "o3", "o4-mini"]},
    {"id": "dashscope", "name": "阿里云百炼（通义千问）",
     "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "models": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen-long", "qwen-vl-max", "qwen2.5-72b-instruct"]},
    {"id": "hunyuan", "name": "腾讯混元", "base": "https://api.hunyuan.cloud.tencent.com/v1",
     "models": ["hunyuan-turbos-latest", "hunyuan-pro", "hunyuan-standard", "hunyuan-lite"]},
    {"id": "zhipu", "name": "智谱 GLM", "base": "https://open.bigmodel.cn/api/paas/v4",
     "models": ["glm-4-plus", "glm-4-flash", "glm-4-air", "glm-4v-plus"]},
    {"id": "moonshot", "name": "月之暗面 Kimi", "base": "https://api.moonshot.cn/v1",
     "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k", "kimi-k2-0711-preview"]},
    {"id": "siliconflow", "name": "硅基流动", "base": "https://api.siliconflow.cn/v1",
     "models": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct"]},
]


def _provider(pid: str) -> dict | None:
    return next((p for p in PROVIDERS if p["id"] == pid), None)


def _list_models(base: str = "", key: str = "", current: str = "", provider: str = "") -> dict:
    """向接口要可用模型列表（兼容 /models 与 /v1/models）；官方不提供时回落到内置清单。"""
    import urllib.request

    cfg = core.load_config()
    preset = _provider(provider) if provider else None
    base = _normalize_base(base or (preset or {}).get("base") or cfg.get("base_url") or "")
    key = str(key or cfg.get("api_key") or "")
    current = current or cfg.get("model", "")
    fallback = list((preset or {}).get("models") or [])
    if not base or not key:
        return {"ok": False, "error": "还没配接口地址或 key", "models": [], "current": current}

    host = base
    for suffix in ("/v1", "/v1beta"):
        if host.endswith(suffix):
            host = host[: -len(suffix)]
            break
    tries = [base + "/models"]
    if host + "/v1/models" not in tries:
        tries.append(host + "/v1/models")

    last_error = ""
    for url in tries:
        try:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            items = data.get("data") if isinstance(data, dict) else data
            models = []
            for it in items or []:
                mid = it.get("id") if isinstance(it, dict) else str(it)
                if mid:
                    models.append(str(mid))
            if models:
                models.sort()
                return {"ok": True, "models": models, "current": current, "base_url": base}
            last_error = "接口没有返回模型列表"
        except Exception as exc:
            last_error = core.friendly_error(f"{type(exc).__name__}: {exc}") if hasattr(core, "friendly_error") else str(exc)

    if fallback:
        return {"ok": True, "models": fallback, "current": current, "base_url": base,
                "source": "preset",
                "note": "官方接口不提供模型列表，用内置清单（可手填其它型号）"}
    return {"ok": False, "models": [], "current": current, "base_url": base, "error": last_error}


def _pricing_map(base: str) -> dict:
    """从 new-api 的公开 /api/pricing 拿价格倍率，用于在选择器里显示 0.35x。"""
    import urllib.request

    host = base.rstrip("/")
    for suffix in ("/v1", "/v1beta", "/api"):
        if host.endswith(suffix):
            host = host[: -len(suffix)]
            break
    try:
        req = urllib.request.Request(host + "/api/pricing", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return {}
    out: dict[str, dict] = {}
    for it in data.get("data") or []:
        name = str(it.get("model_name") or "").strip().lower()
        if not name:
            continue
        try:
            ratio = float(it.get("model_ratio") or 0)
        except Exception:
            ratio = 0.0
        out[name] = {"ratio": ratio, "quota_type": it.get("quota_type")}
    return out


def _safe_out_paths(paths) -> list[Path]:
    """只允许 data/outputs 下的文件，防止通过接口删到别处。"""
    base = (ROOT / "data" / "outputs").resolve()
    out: list[Path] = []
    for rel in paths if isinstance(paths, list) else []:
        target = (ROOT / str(rel)).resolve()
        if base in target.parents and target.is_file():
            out.append(target)
    return out


def _zip_outputs(paths) -> dict:
    import io

    files = _safe_out_paths(paths)
    if not files:
        return {"ok": False, "error": "没有可打包的文件"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, f.relative_to(ROOT / "data" / "outputs").as_posix())
    data = buf.getvalue()
    name = time.strftime("产出物-%Y%m%d-%H%M%S.zip")
    target = ROOT / "data" / "outputs" / name
    target.write_bytes(data)
    return {"ok": True, "path": f"data/outputs/{name}", "size": len(data)}


def _delete_outputs(paths) -> dict:
    files = _safe_out_paths(paths)
    removed = 0
    for f in files:
        try:
            f.unlink()
            removed += 1
        except Exception:
            pass
    return {"ok": True, "removed": removed, "files": _outputs()}


def _tail_logs(name: str) -> dict:
    mapping = {"main": "desktop-main.log", "server": "desktop-server.log", "app": "desktop-app.log"}
    fname = mapping.get(name, mapping["main"])
    path = ROOT / "data" / "agent" / fname
    if not path.is_file():
        return {"ok": True, "name": name, "text": f"（还没有 {fname}）"}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "name": name, "text": "\n".join(lines[-300:]), "lines": len(lines)}


def _is_sensitive(path: Path) -> bool:
    """这些文件不给静态下载：key、隐私档案、浏览器 profile。"""
    rel = path.relative_to(ROOT).as_posix().lower()
    exact = {"data/agent/config.json", "data/profile/secrets.md",
             "data/agent/ui-state.json", "data/agent/skills.json"}
    if rel in exact:
        return True
    return rel.startswith(("data/agent/desktop-profile", "backups/")) or rel.endswith((".key", ".pem", ".pfx"))


def _safe_filename(name: str) -> str:
    """去掉路径和危险字符，保留中文与扩展名。"""
    base = Path(str(name or "file")).name
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip(". ")
    return base[:120] or "file"


def _unique_path(dir_: Path, name: str) -> Path:
    """同名文件自动加 -2、-3，绝不覆盖。"""
    target = dir_ / name
    if not target.exists():
        return target
    stem, suffix = Path(name).stem, Path(name).suffix
    n = 2
    while (dir_ / f"{stem}-{n}{suffix}").exists():
        n += 1
    return dir_ / f"{stem}-{n}{suffix}"


def _safe_path(rel: str) -> Path | None:
    """项目内 + 非敏感 + 是文件，才允许后续读取。"""
    target = (ROOT / str(rel or "")).resolve()
    root = ROOT.resolve()
    if target != root and root not in target.parents:
        return None
    if _is_sensitive(target) or not target.is_file():
        return None
    return target


def _safe_slug(name: str) -> str:
    """技能目录名：只留中英文数字和连字符。"""
    s = re.sub(r"[^\w\u4e00-\u9fa5-]+", "-", str(name or "")).strip("-")
    return s[:48] or "skill"


BACKUPS = ROOT / "backups"
UPLOADS = ROOT / "data" / "agent" / "uploads"
MAX_BODY = 64 * 1024 * 1024   # 单个请求体上限
CHAT_LIMIT = 30               # 60 秒内允许的对话次数（防脚本刷额度）
CHAT_WINDOW = 60
_chat_hits: dict[str, list[float]] = {}
_chat_lock = threading.Lock()
_backup_lock = threading.RLock()
_session_locks: dict[str, threading.Lock] = {}
_session_locks_guard = threading.Lock()


def _session_lock(sid: str) -> threading.Lock:
    with _session_locks_guard:
        return _session_locks.setdefault(sid, threading.Lock())


def _allow_chat(ip: str) -> bool:
    now = time.time()
    with _chat_lock:
        hits = [t for t in _chat_hits.get(ip, []) if now - t < CHAT_WINDOW]
        if len(hits) >= CHAT_LIMIT:
            _chat_hits[ip] = hits
            return False
        hits.append(now)
        _chat_hits[ip] = hits
        return True


def _list_backups() -> list[dict]:
    if not BACKUPS.is_dir():
        return []
    out = []
    entries = [(f.stat(), f) for f in BACKUPS.glob("data-*.zip")]
    for st, f in sorted(entries, key=lambda entry: (entry[0].st_mtime_ns, entry[1].name), reverse=True):
        out.append({
            "name": f.name,
            "size": st.st_size,
            "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
        })
    return out[:30]


def _run_backup(keep: str | None = None) -> dict:
    """调 scripts/backup.py --force 生成一份新备份。"""
    import subprocess

    script = ROOT / "scripts" / "backup.py"
    if not script.is_file():
        return {"ok": False, "error": "找不到 scripts/backup.py"}
    try:
        command = [sys.executable, str(script), "--force"]
        if keep:
            command += ["--keep", keep]
        with _backup_lock:
            r = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, timeout=180,
                               encoding="utf-8", errors="replace")
            if r.returncode != 0:
                return {"ok": False, "error": (r.stderr or r.stdout or "备份失败").strip()[:300]}
            return {"ok": True, "backups": _list_backups(),
                    "note": (r.stdout or "").strip().splitlines()[-1][:200] if r.stdout else ""}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _restore_backup(name: str) -> dict:
    """完整读取快照，保存恢复前备份，再替换快照中的数据文件。"""
    from backup import includes_member

    if not re.fullmatch(r"data-\d{8}-\d{6}(?:-[0-9a-f]{16})?\.zip", name or ""):
        return {"ok": False, "error": "备份文件名不合法"}
    src = BACKUPS / name
    data = (ROOT / "data").resolve()
    with _backup_lock:
        if not src.is_file():
            return {"ok": False, "error": "备份不存在"}
        try:
            with tempfile.TemporaryDirectory(prefix=".restore-", dir=BACKUPS) as folder:
                files = {}
                with zipfile.ZipFile(src) as archive:
                    for info in archive.infolist():
                        if info.is_dir():
                            continue
                        target = (ROOT / info.filename).resolve()
                        if (not includes_member(info.filename) or data not in target.parents
                                or not includes_member("data/" + target.relative_to(data).as_posix())
                                or target in files):
                            return {"ok": False, "error": "备份包含重复或不在恢复范围内的文件。"}
                        draft = Path(folder) / str(len(files))
                        with archive.open(info) as source, draft.open("wb") as output:
                            shutil.copyfileobj(source, output)
                        files[target] = draft

                safety = _run_backup(keep=name)
                if not safety.get("ok"):
                    return {"ok": False, "error": "恢复前自动备份失败：" + str(safety.get("error"))}
                _apply_restored_files(files, Path(folder))
        except (OSError, RuntimeError, zipfile.BadZipFile, ValueError) as exc:
            return {"ok": False, "error": f"恢复失败：{type(exc).__name__}: {exc}"}
        return {"ok": True, "restored": name, "backups": _list_backups()}


def _apply_restored_files(files: dict[Path, Path], staging: Path) -> None:
    originals = {}
    applied = []
    for index, target in enumerate(files):
        if target.exists():
            original = staging / f"original-{index}"
            shutil.copy2(target, original)
            originals[target] = original
    try:
        for target, draft in files.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            draft.replace(target)
            applied.append(target)
    except OSError:
        rollback_failed = False
        for target in reversed(applied):
            try:
                if target in originals:
                    originals[target].replace(target)
                else:
                    target.unlink()
            except OSError:
                rollback_failed = True
        if rollback_failed:
            raise OSError("部分文件未能撤回，请使用恢复前生成的备份。")
        raise

# 复用知识入库里的解析器，避免为预览再写一套
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import ingest as _ingest  # noqa: E402
except Exception:  # 解析器不可用时预览降级为"不支持"
    _ingest = None

LOCK = threading.Lock()


# ---------------------------------------------------------------- 会话

def session_path(sid: str) -> Path:
    safe = "".join(c for c in sid if c.isalnum() or c in "-_")
    return SESSIONS / f"{safe}.json"


def load_session(sid: str) -> dict | None:
    p = session_path(sid)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_session(sess: dict) -> None:
    sess["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    session_path(sess["id"]).write_text(
        json.dumps(sess, ensure_ascii=False, indent=2), encoding="utf-8")


def new_session(title: str = "新会话") -> dict:
    sid = uuid.uuid4().hex[:12]
    sess = {"id": sid, "title": title, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated": "", "llm": [], "display": []}
    save_session(sess)
    return sess


def list_sessions() -> list[dict]:
    out = []
    for p in sorted(SESSIONS.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        first_user = next((m["text"] for m in d.get("display", [])
                           if m.get("role") == "user"), "")
        out.append({
            "id": d.get("id", p.stem),
            "title": (d.get("title") or first_user[:24] or "新会话"),
            "updated": d.get("updated", ""),
            "count": len([m for m in d.get("display", []) if m.get("role") == "user"]),
            "pinned": bool(d.get("pinned")),
            "archived": bool(d.get("archived")),
        })
    # 置顶优先，其次按更新时间
    out.sort(key=lambda x: (x["pinned"], x.get("updated", "")), reverse=True)
    return out


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "DocFactoryAgent/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 安静一点，只记错误
        if " 4" in (fmt % args) or " 5" in (fmt % args):
            print(f"[{self.address_string()}] {fmt % args}")

    # ---------- 基础响应
    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text: str, code: int = 200, ctype: str = "text/plain; charset=utf-8") -> None:
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _install_plugin(self, body: dict) -> dict:
        """安装插件：含 plugin.json 的 .zip。"""
        data_url = str(body.get("dataUrl") or "")
        m = re.match(r"data:[^;,]+;base64,(.*)$", data_url, re.S)
        if not m:
            return {"ok": False, "error": "没有收到压缩包"}
        try:
            raw = base64.b64decode(m.group(1))
        except Exception:
            return {"ok": False, "error": "文件解码失败"}
        if raw[:2] != b"PK":
            return {"ok": False, "error": "请上传 .zip 包"}
        plugins_dir = core.PLUGINS_DIR
        plugins_dir.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    zf.extractall(tmp)
                meta_file = next((p for p in Path(tmp).rglob("plugin.json")), None)
                if meta_file is None:
                    return {"ok": False, "error": "压缩包里没有 plugin.json"}
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                pid = _safe_slug(meta.get("name") or meta_file.parent.name)
                dest = plugins_dir / pid
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.copytree(meta_file.parent, dest)
                return {"ok": True, "id": pid, "plugins": core.list_plugins()}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _install_skill(self, body: dict) -> dict:
        """安装技能：.md 单文件，或含 SKILL.md 的 .zip 包。"""
        data_url = str(body.get("dataUrl") or "")
        raw: bytes
        m = re.match(r"data:[^;,]+;base64,(.*)$", data_url, re.S)
        if m:
            try:
                raw = base64.b64decode(m.group(1))
            except Exception:
                return {"ok": False, "error": "文件解码失败"}
        elif body.get("text"):
            raw = str(body["text"]).encode("utf-8")
        else:
            return {"ok": False, "error": "没有收到文件内容"}

        name_hint = str(body.get("name") or body.get("filename") or "skill").strip()
        skills_dir = core.SKILLS_DIR
        skills_dir.mkdir(parents=True, exist_ok=True)

        try:
            if raw[:2] == b"PK":
                with tempfile.TemporaryDirectory() as tmp:
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        zf.extractall(tmp)
                    root = Path(tmp)
                    md = next((p for p in root.rglob("SKILL.md")), None)
                    if md is None:
                        return {"ok": False, "error": "压缩包里没有 SKILL.md"}
                    folder = md.parent
                    meta, _ = core._front_matter(md.read_text(encoding="utf-8", errors="replace"))
                    sid = _safe_slug(meta.get("name") or folder.name)
                    dest = skills_dir / sid
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(folder, dest)
                    return {"ok": True, "id": sid, "skills": core.list_skills()}

            text = raw.decode("utf-8", errors="replace")
            meta, body_text = core._front_matter(text)
            if not body_text.strip():
                return {"ok": False, "error": "SKILL.md 内容为空"}
            sid = _safe_slug(meta.get("name") or Path(name_hint).stem)
            dest = skills_dir / sid
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "SKILL.md").write_text(text, encoding="utf-8")
            return {"ok": True, "id": sid, "skills": core.list_skills()}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _extract_files(self, files: list[dict]) -> str:
        """把附件转成可读文本，供模型参考。解析不了的如实说明。"""
        if _ingest is None:
            return "（服务端解析器不可用，附件内容无法读取）"
        chunks = []
        for f in files[:5]:
            target = (ROOT / str(f["path"])).resolve()
            name = str(f.get("name") or target.name)
            if not target.is_file():
                chunks.append(f"文件：{name}（文件不存在）")
                continue
            try:
                content, kind = _ingest.read_any(target)
                chunks.append(f"文件：{name}（{kind}）\n{content[:6000]}")
            except ValueError as exc:
                chunks.append(f"文件：{name}（暂不支持解析：{exc}）")
            except Exception as exc:
                chunks.append(f"文件：{name}（解析失败：{type(exc).__name__}）")
        return "\n\n---\n\n".join(chunks)[:12000]

    def _send_markdown(self, sess: dict) -> None:
        """把会话导出成 markdown 附件。"""
        lines = [f"# {sess.get('title') or '会话'}", ""]
        for m in sess.get("display", []):
            if m.get("role") == "user":
                lines.append("## 我")
                if m.get("images"):
                    lines.append(f"（图片 {len(m['images'])} 张）")
                lines.append("")
                lines.append(m.get("text", ""))
            else:
                lines.append("## 文档工厂 Agent")
                lines.append("")
                lines.append(m.get("text", ""))
            lines.append("")
        data = "\n".join(lines).encode("utf-8")
        fname = f"{sess.get('title') or 'session'}.md".replace("/", "_").replace("\\", "_")
        self.send_response(200)
        self.send_header("Content-Type", "text/markdown; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition",
                         f"attachment; filename*=UTF-8''{quote(fname)}")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._text("not found", 404)
            return
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 界面文件不缓存，改完刷新就生效（html 也要，否则按钮结构会停留在旧版本）
        cache = "no-store" if path.suffix in {".js", ".css", ".html"} else "max-age=60"
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        raw = getattr(self, "_raw_body", b"")
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    # ---------- 路由
    def do_GET(self):
        url = urlparse(self.path)
        p = url.path

        if p in ("/", "/index.html"):
            return self._file(WEB / "index.html")
        if p == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if p.startswith("/web/"):
            rel = p[len("/web/"):]
            target = (WEB / rel).resolve()
            if WEB.resolve() in target.parents or target.parent == WEB.resolve():
                return self._file(target)
            return self._text("forbidden", 403)

        if p == "/api/state":
            cfg = core.load_config()
            return self._json({
                "online": core.online(cfg),
                "model": cfg["model"] if core.online(cfg) else "",
                "base_url": cfg["base_url"] if core.online(cfg) else "",
                "templates": _templates(),
            })

        if p == "/api/sessions":
            return self._json({"sessions": list_sessions()})

        if p == "/api/session":
            sid = (parse_qs(url.query).get("id") or [""])[0]
            sess = load_session(sid)
            if not sess:
                return self._json({"error": "会话不存在"}, 404)
            return self._json({"session": sess,
                               "usage": core.usage_snapshot(sess) if core else None})

        if p == "/api/outputs":
            return self._json({"files": _outputs()})

        if p == "/api/templates":
            from factory import template_form
            name = (parse_qs(url.query).get("name") or [""])[0]
            if not name:
                return self._json({"templates": _templates()})
            try:
                return self._json({"form": template_form(name)})
            except SystemExit:
                return self._json({"error": "找不到该模板，请重新选择。"})

        if p == "/api/favorites":
            return self._json({"favorites": core.list_favorites()})

        if p == "/api/knowledge":
            return self._json(_knowledge_index())

        if p == "/api/sessions/export":
            return self._json(_sessions_zip())

        if p == "/api/logs":
            name = (parse_qs(url.query).get("name") or ["main"])[0]
            return self._json(_tail_logs(name))

        if p == "/api/preview":
            rel = (parse_qs(url.query).get("path") or [""])[0]
            target = (ROOT / rel).resolve()
            root = ROOT.resolve()
            if target != root and root not in target.parents:
                return self._json({"ok": False, "error": "路径不在项目内"}, 200)
            if _is_sensitive(target):
                return self._json({"ok": False, "error": "这个文件不允许预览"}, 200)
            return self._json(preview_text(rel))

        if p == "/api/preview/pdf":
            rel = (parse_qs(url.query).get("path") or [""])[0]
            target = (ROOT / rel).resolve()
            root = ROOT.resolve()
            if (target != root and root not in target.parents) or not target.is_file() or _is_sensitive(target):
                return self._json({"ok": False, "error": "文件不存在"}, 200)
            try:
                pdf = convert_to_pdf(target)
                rel_pdf = str(pdf.relative_to(ROOT)).replace("\\", "/")
                return self._json({"ok": True, "url": "/api/file?path=" + rel_pdf})
            except Exception as exc:
                return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 200)

        if p == "/api/layout/page":
            query = parse_qs(url.query)
            name = query.get("pdf", [""])[0]
            number = query.get("number", [""])[0]
            if not re.fullmatch(r"[a-f0-9]{16}\.pdf", name) or not re.fullmatch(r"[1-9]\d{0,5}", number):
                return self._text("页面不存在", 404)
            try:
                body = _layout_page_image(PREVIEW_DIR / name, int(number))
            except (ImportError, OSError, ValueError, RuntimeError, IndexError):
                return self._text("页面预览不可用", 404)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if p == "/api/skills":
            return self._json({"skills": core.list_skills() if core else []})

        if p == "/api/plugins":
            return self._json({"plugins": core.list_plugins(), "builtin": len(core.TOOL_IMPL)})

        if p == "/api/backups":
            return self._json({"backups": _list_backups()})

        if p == "/api/skills/read":
            sid = (parse_qs(url.query).get("id") or [""])[0]
            return self._json({"id": sid, "text": core.skill_text(sid) if core else ""})

        if p == "/api/session/search":
            q = (parse_qs(url.query).get("q") or [""])[0].strip()
            return self._json({"results": search_sessions(q)})

        if p == "/api/session/export":
            sid = (parse_qs(url.query).get("id") or [""])[0]
            sess = load_session(sid)
            if not sess:
                return self._json({"ok": False, "error": "会话不存在"}, 404)
            return self._send_markdown(sess)

        if p == "/api/version":
            # 前端资源一改就换个版本号，页面据此自动刷新，避免窗口停在旧样式
            import hashlib
            h = hashlib.sha256()
            for f in sorted(WEB.rglob("*")):
                if f.is_file():
                    h.update(f.name.encode("utf-8"))
                    h.update(str(f.stat().st_mtime_ns).encode("ascii"))
            return self._json({"v": h.hexdigest()[:16], "version": VERSION})

        if p == "/api/inbox":
            inbox = ROOT / "data" / "inbox"
            files = []
            if inbox.is_dir():
                for f in sorted(inbox.iterdir()):
                    if f.is_file() and f.suffix.lower() in {".docx", ".xlsx", ".pptx"}:
                        files.append({
                            "name": f.name,
                            "path": str(f.relative_to(ROOT)).replace("\\", "/"),
                            "size": round(f.stat().st_size / 1024, 1),
                        })
            return self._json({"files": files})

        if p == "/api/file":
            rel = (parse_qs(url.query).get("path") or [""])[0]
            target = (ROOT / rel).resolve()
            root = ROOT.resolve()
            # 只允许项目目录内的文件，且不能顺着前缀绕过（如 xxx-evil）
            if target != root and root not in target.parents:
                return self._text("forbidden", 403)
            if _is_sensitive(target):
                return self._text("forbidden", 403)
            return self._file(target)

        if p == "/api/providers":
            return self._json({"providers": PROVIDERS})

        if p == "/api/models":
            return self._json(_list_models())

        if p == "/api/config":
            cfg = core.load_config()
            key = cfg["api_key"]
            return self._json({
                "base_url": cfg["base_url"],
                "model": cfg["model"],
                "has_key": bool(key),
                "key_hint": (key[:4] + "…" + key[-4:]) if len(key) > 8 else ("已保存" if key else ""),
            })

        return self._text("not found", 404)

    def do_POST(self):
        # 必须先把请求体读完：HTTP/1.1 keep-alive 下，没读的 body 会污染下一条请求
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            # 超大请求直接拒绝，避免把内存打满（上传走 /api/upload 有单独限制）
            self._raw_body = b""
            return self._json({"ok": False, "error": "请求体太大（上限 64MB）"}, 413)
        self._raw_body = self.rfile.read(length) if length else b""
        p = urlparse(self.path).path

        if p == "/api/session/new":
            sess = new_session()
            return self._json({"session": sess})

        if p == "/api/config":
            patch = self._body()
            core.save_config(patch)
            return self._json({"ok": True, "online": core.online()})

        if p == "/api/chat":
            return self._chat()

        if p == "/api/templates/generate":
            body = self._body()
            values = body.get("values")
            if not isinstance(values, dict) or any(not isinstance(v, str) for v in values.values()):
                return self._json({"error": "请重新填写模板字段。"})
            with _TEMPLATE_GENERATION_LOCK:
                result = core.tool_generate({"template": body.get("template"), "values": values})
            return self._json(_template_result(result))

        if p == "/api/templates/layout":
            body = self._body()
            return self._json(_review_template_layout(body))

        if p == "/api/upload":
            return self._upload()

        if p == "/api/upload_file":
            return self._upload_file()

        if p == "/api/upload/chunk":
            return self._upload_chunk()

        if p == "/api/session/delete":
            body = self._body()
            sid = str(body.get("id") or "")
            path = session_path(sid)
            if path.is_file():
                path.unlink()
                return self._json({"ok": True})
            return self._json({"ok": False, "error": "会话不存在"}, 404)

        if p == "/api/session/rename":
            body = self._body()
            sess = load_session(str(body.get("id") or ""))
            if not sess:
                return self._json({"ok": False, "error": "会话不存在"}, 404)
            title = str(body.get("title") or "").strip()[:60]
            if not title:
                return self._json({"ok": False, "error": "标题不能为空"}, 400)
            sess["title"] = title
            save_session(sess)
            return self._json({"ok": True, "title": title})

        if p == "/api/session/fork":
            body = self._body()
            src = load_session(str(body.get("id") or ""))
            if not src:
                return self._json({"ok": False, "error": "会话不存在"}, 404)
            display = src.get("display", [])
            try:
                index = int(body.get("index", len(display) - 1))
            except (TypeError, ValueError):
                index = len(display) - 1
            index = max(-1, min(index, len(display) - 1))
            if index < 0:
                return self._json({"ok": False, "error": "没有可分支的消息"}, 400)
            kept = [dict(m) for m in display[: index + 1]]
            # 从 display 重建一份干净上下文（工具调用细节不搬，避免接错 id）
            llm = []
            for m in kept:
                if m.get("role") == "user":
                    llm.append({"role": "user", "content": m.get("text") or "（附件消息）"})
                else:
                    llm.append({"role": "assistant", "content": m.get("text") or ""})
            new = new_session()
            new["display"] = kept
            new["llm"] = llm
            new["title"] = (src.get("title") or "会话") + " · 分支"
            new["forked_from"] = src.get("id")
            save_session(new)
            return self._json({"ok": True, "session": {"id": new["id"], "title": new["title"]}})

        if p == "/api/backups":
            return self._json({"backups": _list_backups()})

        if p == "/api/sessions/import":
            body = self._body()
            m = re.match(r"data:[^;,]+;base64,(.*)$", str(body.get("dataUrl") or ""), re.S)
            if not m:
                return self._json({"ok": False, "error": "没有收到文件"})
            try:
                raw = base64.b64decode(m.group(1))
            except Exception:
                return self._json({"ok": False, "error": "解码失败"})
            return self._json(_sessions_import(raw))

        if p == "/api/outputs/zip":
            body = self._body()
            return self._json(_zip_outputs(body.get("paths") or []))

        if p == "/api/outputs/delete":
            body = self._body()
            return self._json(_delete_outputs(body.get("paths") or []))

        if p == "/api/models/probe":
            body = self._body()
            return self._json(_list_models(str(body.get("base_url") or ""),
                                           str(body.get("api_key") or ""),
                                           provider=str(body.get("provider") or "")))

        if p == "/api/favorites/add":
            body = self._body()
            return self._json(core.add_favorite(
                str(body.get("path") or ""),
                str(body.get("name") or ""),
                str(body.get("note") or ""),
            ))

        if p == "/api/favorites/delete":
            body = self._body()
            return self._json(core.delete_favorite(str(body.get("id") or "")))

        if p == "/api/plugins/toggle":
            body = self._body()
            pid = str(body.get("id") or "").strip()
            if not pid:
                return self._json({"ok": False, "error": "缺少插件 id"}, 400)
            path = core.PLUGIN_STATE
            path.parent.mkdir(parents=True, exist_ok=True)
            state = {}
            if path.is_file():
                try:
                    state = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    state = {}
            state[pid] = bool(body.get("enabled"))
            path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            return self._json({"ok": True, "plugins": core.list_plugins()})

        if p == "/api/plugins/delete":
            body = self._body()
            pid = str(body.get("id") or "").strip()
            target = (core.PLUGINS_DIR / pid).resolve()
            if not str(target).startswith(str(core.PLUGINS_DIR.resolve())) or not target.is_dir():
                return self._json({"ok": False, "error": "插件不存在"}, 404)
            shutil.rmtree(target)
            return self._json({"ok": True, "plugins": core.list_plugins()})

        if p == "/api/plugins/install":
            body = self._body()
            return self._json(self._install_plugin(body))

        if p == "/api/backup/create":
            return self._json(_run_backup())

        if p == "/api/backup/restore":
            body = self._body()
            return self._json(_restore_backup(str(body.get("name") or "")))

        if p == "/api/skills/toggle":
            body = self._body()
            sid = str(body.get("id") or "").strip()
            if not sid:
                return self._json({"ok": False, "error": "缺少技能 id"}, 400)
            path = core.SKILL_STATE
            path.parent.mkdir(parents=True, exist_ok=True)
            state = {}
            if path.is_file():
                try:
                    state = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    state = {}
            state[sid] = bool(body.get("enabled"))
            path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            return self._json({"ok": True, "skills": core.list_skills()})

        if p == "/api/skills/delete":
            body = self._body()
            sid = str(body.get("id") or "").strip()
            target = (core.SKILLS_DIR / sid).resolve()
            if not str(target).startswith(str(core.SKILLS_DIR.resolve())) or not target.is_dir():
                return self._json({"ok": False, "error": "技能不存在"}, 404)
            shutil.rmtree(target)
            return self._json({"ok": True, "skills": core.list_skills()})

        if p == "/api/skills/install":
            body = self._body()
            return self._json(self._install_skill(body))

        if p == "/api/session/meta":
            body = self._body()
            sess = load_session(str(body.get("id") or ""))
            if not sess:
                return self._json({"ok": False, "error": "会话不存在"}, 404)
            for key in ("pinned", "archived"):
                if key in body:
                    sess[key] = bool(body[key])
            save_session(sess)
            return self._json({"ok": True, "pinned": bool(sess.get("pinned")),
                               "archived": bool(sess.get("archived"))})

        if p == "/api/session/export":
            sid = (parse_qs(url.query).get("id") or [""])[0]
            sess = load_session(sid)
            if not sess:
                return self._json({"ok": False, "error": "会话不存在"}, 404)
            return self._send_markdown(sess)

        if p == "/api/test":
            # 用一次极短的补全验证 key/地址/模型是否可用（可带表单里的临时值）
            over = self._body() or {}
            cfg = core.load_config()
            for k in ("base_url", "model", "api_key"):
                if over.get(k):
                    cfg[k] = over[k]
            if not cfg.get("api_key"):
                return self._json({"ok": False, "error": "还没填 API Key"}, 200)
            started = time.time()
            try:
                resp = core._post_json(
                    cfg["base_url"].rstrip("/") + "/chat/completions",
                    {"Content-Type": "application/json",
                     "Authorization": f"Bearer {cfg['api_key']}"},
                    {"model": cfg["model"],
                     "messages": [{"role": "user", "content": "ping（只回复 ok）"}],
                     "max_tokens": 8, "temperature": 0},
                    timeout=25,
                )
                reply = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content", "")
                return self._json({"ok": True, "ms": int((time.time() - started) * 1000),
                                   "model": cfg["model"], "reply": (reply or "").strip()[:60]})
            except Exception as exc:
                return self._json({"ok": False, "error": str(exc)[:300]}, 200)

        return self._text("not found", 404)

    # ---------- 图片上传
    def _upload_file(self) -> None:
        """单个附件（docx/xlsx/pptx/md/txt/pdf…）：base64 直传，落盘后返回路径。"""
        import base64

        body = self._body()
        name = str(body.get("name") or "file")
        data_url = str(body.get("dataUrl") or "")
        m = re.match(r"data:[^;,]*;base64,(.*)$", data_url, re.S)
        if not m:
            return self._json({"ok": False, "error": "不是合法的文件数据"}, 200)
        try:
            raw = base64.b64decode(m.group(1))
        except Exception:
            return self._json({"ok": False, "error": "base64 解码失败"}, 200)
        if len(raw) > MAX_BODY:
            return self._json({"ok": False, "error": "文件超过 64MB"}, 200)
        sid = "".join(c for c in str(body.get("session_id") or "") if c.isalnum()) or "shared"
        dest_dir = UPLOADS / sid
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = _unique_path(dest_dir, _safe_filename(name))
        target.write_bytes(raw)
        return self._json({"ok": True, "path": str(target.relative_to(ROOT)).replace("\\", "/"),
                           "name": target.name, "size": len(raw)})

    def _upload_chunk(self) -> None:
        """分片上传：同一 uploadId 收齐所有 part 后合并，断掉重传只补缺片。"""
        import base64

        body = self._body()
        upload_id = re.sub(r"[^A-Za-z0-9_-]", "", str(body.get("uploadId") or ""))[:40]
        name = _safe_filename(str(body.get("name") or "file"))
        try:
            index = int(body.get("index"))
            total = int(body.get("total"))
        except Exception:
            return self._json({"ok": False, "error": "缺少分片参数"}, 200)
        if not upload_id or total <= 0 or not (0 <= index < total):
            return self._json({"ok": False, "error": "分片参数不合法"}, 200)
        data_url = str(body.get("dataUrl") or "")
        m = re.match(r"data:[^;,]*;base64,(.*)$", data_url, re.S)
        if not m:
            return self._json({"ok": False, "error": "分片数据不合法"}, 200)
        raw = base64.b64decode(m.group(1))
        parts = UPLOADS / ".parts" / upload_id
        parts.mkdir(parents=True, exist_ok=True)
        (parts / f"{index:04d}.part").write_bytes(raw)
        have = len(list(parts.glob("*.part")))
        if have < total:
            return self._json({"ok": True, "received": have, "total": total, "done": False})
        sid = "".join(c for c in str(body.get("session_id") or "") if c.isalnum()) or "shared"
        dest_dir = UPLOADS / sid
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = _unique_path(dest_dir, name)
        with open(target, "wb") as out:
            for i in range(total):
                part = parts / f"{i:04d}.part"
                if part.is_file():
                    out.write(part.read_bytes())
        shutil.rmtree(parts, ignore_errors=True)
        return self._json({"ok": True, "done": True, "path": str(target.relative_to(ROOT)).replace("\\", "/"),
                           "name": target.name, "size": target.stat().st_size})

    def _upload(self) -> None:
        import base64
        import re as _re

        body = self._body()
        items = body.get("files") or []
        sid = "".join(c for c in str(body.get("session_id") or "") if c.isalnum()) or "shared"
        base = ROOT / "data" / "agent" / "uploads" / sid
        base.mkdir(parents=True, exist_ok=True)
        ext_by_mime = {"image/jpeg": ".jpg", "image/png": ".png",
                       "image/gif": ".gif", "image/webp": ".webp", "image/bmp": ".bmp"}
        saved, errors = [], []
        total = 0
        for item in items[:8]:
            data_url = str(item.get("dataUrl") or "")
            m = _re.match(r"data:(image/[a-zA-Z0-9.+-]+);base64,(.+)", data_url, _re.S)
            if not m:
                errors.append("不是合法的图片数据")
                continue
            try:
                raw = base64.b64decode(m.group(2))
            except Exception:
                errors.append("图片解码失败")
                continue
            if len(raw) > 12 * 1024 * 1024:
                errors.append("单张超过 12MB")
                continue
            total += len(raw)
            if total > 40 * 1024 * 1024:
                errors.append("总大小超过 40MB")
                break
            ext = ext_by_mime.get(m.group(1).lower(), ".png")
            fname = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}{ext}"
            (base / fname).write_bytes(raw)
            rel = (base / fname).relative_to(ROOT).as_posix()
            saved.append({"path": rel, "name": str(item.get("name") or fname)[:80],
                          "size": len(raw),
                          "url": "/api/file?path=" + rel})
        return self._json({"images": saved, "errors": errors})

    # ---------- 流式对话
    def _chat(self) -> None:
        if not _allow_chat(self.client_address[0] if self.client_address else "127.0.0.1"):
            return self._json({"error": f"发得太快了，一分钟内最多 {CHAT_LIMIT} 轮，稍等一下再发"}, 429)
        body = self._body()
        sid = str(body.get("session_id") or "")
        # 同一会话只允许一个请求在跑：否则两边各存一次，先完成的那轮会被覆盖掉
        lock = _session_lock(sid) if sid else None
        if lock and not lock.acquire(blocking=False):
            return self._json({"error": "这个会话正在生成回答，等它结束再发；或新建一个会话"}, 409)
        try:
            self._chat_inner(body, sid)
        finally:
            if lock:
                lock.release()

    def _chat_inner(self, body: dict, sid: str) -> None:
        text = str(body.get("message") or "").strip()
        images = [i for i in (body.get("images") or [])
                  if isinstance(i, dict) and i.get("path")
                  and str((ROOT / str(i["path"])).resolve()).startswith(str(ROOT.resolve()))]
        files = [f for f in (body.get("files") or [])
                 if isinstance(f, dict) and f.get("path")
                 and str((ROOT / str(f["path"])).resolve()).startswith(str(ROOT.resolve()))]
        regenerate = bool(body.get("regenerate"))

        if regenerate:
            # 重新生成：回退到上一条用户消息之前，用同样的内容再跑一轮
            with LOCK:
                sess = load_session(sid)
            if not sess:
                return self._json({"error": "会话不存在"}, 404)
            disp = sess.get("display", [])
            idx = max((i for i, m in enumerate(disp) if m.get("role") == "user"), default=None)
            if idx is None:
                return self._json({"error": "没有可重新生成的消息"}, 400)
            text = disp[idx].get("text", "")
            images = disp[idx].get("images") or []
            files = disp[idx].get("files") or []
            sess["display"] = disp[:idx]
            llm = sess.get("llm", [])
            j = max((i for i, m in enumerate(llm) if m.get("role") == "user"), default=None)
            if j is not None:
                sess["llm"] = llm[:j]
        elif not text and not images and not files:
            return self._json({"error": "消息为空"}, 400)
        else:
            with LOCK:
                sess = load_session(sid) or new_session()

        # 把附件正文抽出来，拼到模型输入里（用户气泡仍只显示文件标签）
        extra = ""
        if files:
            extra = self._extract_files(files)
        favs = [str(x) for x in (body.get("favorites") or []) if str(x).strip()][:5]
        if favs:
            extra += ("\n\n[用户这次在输入框里引用了收藏夹模板：" + "、".join(favs) +
                      "。请先调用 use_favorite 读取它的样本与说明，再按同样的版式生成，不要自创格式。]")

        sid = sess["id"]

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def emit(event: dict) -> None:
            payload = json.dumps(event, ensure_ascii=False)
            self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
            self.wfile.flush()

        emit({"type": "start", "session_id": sid})
        try:
            core.run_turn(sess, text, images, emit, extra=extra, files=files)
        except Exception as exc:  # 任何异常都要让前端看到，不要静默
            emit({"type": "delta", "text": f"处理失败：{type(exc).__name__}: {exc}"})

        with LOCK:
            save_session(sess)
        emit({"type": "done", "session_id": sid})
        try:
            self.wfile.flush()
        except Exception:
            pass


# ---------------------------------------------------------------- 辅助

def _templates() -> list[str]:
    base = ROOT / "data" / "templates"
    names = []
    for d in sorted(base.iterdir()):
        meta = d / "fields.json"
        if d.is_dir() and meta.is_file():
            try:
                names.append(json.loads(meta.read_text(encoding="utf-8")).get("template") or d.name)
            except Exception:
                names.append(d.name)
    return names


def _knowledge_index() -> dict:
    """知识库浏览：按主题目录列出文件与大小，供界面树形展示。"""
    base = ROOT / "data" / "knowledge"
    if not base.is_dir():
        return {"topics": [], "total": 0}
    topics: dict[str, list[dict]] = {}
    total = 0
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(base)
        topic = rel.parts[0] if len(rel.parts) > 1 else "未分类"
        topics.setdefault(topic, []).append({
            "name": p.name,
            "path": str(p.relative_to(ROOT)).replace("\\", "/"),
            "size": round(p.stat().st_size / 1024, 1),
            "time": time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime)),
        })
        total += 1
    return {
        "topics": [{"name": k, "files": v} for k, v in sorted(topics.items())],
        "total": total,
    }


def _sessions_zip() -> dict:
    """把全部会话打成一个 zip，换机器时带走。"""
    import io

    files = sorted(SESSIONS.glob("*.json"))
    if not files:
        return {"ok": False, "error": "还没有会话"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, f"data/agent/sessions/{f.name}")
    name = time.strftime("sessions-%Y%m%d-%H%M%S.zip")
    target = ROOT / "data" / "outputs" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(buf.getvalue())
    return {"ok": True, "path": f"data/outputs/{name}", "count": len(files)}


def _sessions_import(raw: bytes) -> dict:
    """导入会话 zip：文件必须形如 xxx.json，撞名自动加 _imported 后缀。"""
    import io

    if raw[:2] != b"PK":
        return {"ok": False, "error": "请上传 .zip"}
    added = skipped = 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for info in zf.infolist():
                if info.is_dir() or not info.filename.lower().endswith(".json"):
                    continue
                data = zf.read(info)
                try:
                    obj = json.loads(data.decode("utf-8"))
                except Exception:
                    skipped += 1
                    continue
                sid = str(obj.get("id") or Path(info.filename).stem)
                sid = re.sub(r"[^\w\-]+", "", sid) or uuid.uuid4().hex[:8]
                target = SESSIONS / f"{sid}.json"
                if target.exists():
                    target = SESSIONS / f"{sid}_imported.json"
                    obj["id"] = target.stem
                target.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
                added += 1
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "added": added, "skipped": skipped}


def _outputs() -> list[dict]:
    base = ROOT / "data" / "outputs"
    files = [p for p in base.rglob("*") if p.is_file()]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [{
        "name": p.name,
        "path": str(p.relative_to(ROOT)).replace("\\", "/"),
        "size": round(p.stat().st_size / 1024, 1),
        "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)),
    } for p in files[:50]]


PREVIEW_DIR = ROOT / "data" / "agent" / "preview"


def _review_template_layout(body: dict) -> dict:
    from factory import find_template, load_meta
    from layout_check import compare_pdfs

    target = _safe_path(str(body.get("path") or ""))
    outputs = (ROOT / "data" / "outputs").resolve()
    if target is None or outputs not in target.parents:
        return {"error": "找不到生成的 Office 文档。"}
    try:
        directory = find_template(str(body.get("template") or "")).resolve()
        if (ROOT / "data" / "templates").resolve() not in directory.parents:
            return {"error": "找不到该模板原件。"}
        source = (directory / load_meta(directory)["source"]).resolve()
        if directory not in source.parents or not source.is_file() or source.suffix.lower() != target.suffix.lower():
            return {"error": "模板原件与生成文件的格式不匹配。"}
    except (KeyError, OSError, ValueError, SystemExit):
        return {"error": "找不到该模板原件。"}

    expected = body.get("expected", [])
    if (not isinstance(expected, list) or len(expected) > 100
            or any(not isinstance(value, str) or not value.strip() or len(value) > 4000 for value in expected)):
        return {"error": "待核对的字段过多，或包含空字段。"}
    if not _LAYOUT_REVIEW_LOCK.acquire(blocking=False):
        return {"error": "正在复核另一份文档，请稍后再试。"}
    try:
        before = convert_to_pdf(source)
        after = convert_to_pdf(target)
        links = {"source_url": "/api/file?path=" + quote(before.relative_to(ROOT).as_posix()),
                 "target_url": "/api/file?path=" + quote(after.relative_to(ROOT).as_posix()),
                 "source_pdf": before.name, "target_pdf": after.name}
        try:
            return {**links, "report": compare_pdfs(before, after, expected)}
        except Exception as exc:
            return {**links, "review_error": str(exc)}
    except Exception as exc:
        return {"error": "无法渲染真实版式。 " + str(exc)}
    finally:
        _LAYOUT_REVIEW_LOCK.release()


def _layout_page_image(pdf: Path, number: int) -> bytes:
    import io
    import pypdfium2

    if not pdf.is_file() or pdf.resolve().parent != PREVIEW_DIR.resolve():
        raise ValueError("找不到预览")
    with _LAYOUT_IMAGE_LOCK, pypdfium2.PdfDocument(pdf) as document:
        page = document[number - 1]
        try:
            scale = min(1.5, 1400 / max(page.get_size()))
            bitmap = page.render(scale=scale)
            try:
                output = io.BytesIO()
                bitmap.to_pil().save(output, format="PNG")
                return output.getvalue()
            finally:
                bitmap.close()
        finally:
            page.close()


def convert_to_pdf(target: Path) -> Path:
    """将 Office 文档渲染成 PDF，按路径和修改时间缓存。"""
    import hashlib
    from office_pdf import render_pdf

    key = hashlib.sha256(f"{target}|{target.stat().st_mtime_ns}".encode()).hexdigest()[:16]
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    cached = PREVIEW_DIR / f"{key}.pdf"
    if cached.is_file() and cached.stat().st_size > 0:
        return cached
    # LibreOffice 配置深层目录在 Windows 需要短路径。
    with tempfile.TemporaryDirectory(prefix="lo-", ignore_cleanup_errors=True) as profile:
        with tempfile.TemporaryDirectory(prefix=f"preview-{key}-", dir=PREVIEW_DIR) as folder:
            workspace = Path(folder)
            pdf = render_pdf(target, workspace, Path(profile))
            if not cached.is_file() or not cached.stat().st_size:
                pdf.replace(cached)
    return cached


def search_sessions(q: str, limit: int = 30) -> list[dict]:
    """在会话正文里做关键词搜索，返回命中片段（不返回整段历史）。"""
    if not q:
        return []
    ql = q.lower()
    out = []
    for p in sorted(SESSIONS.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        hit = ""
        for m in d.get("display", []):
            text = str(m.get("text") or "")
            idx = text.lower().find(ql)
            if idx >= 0:
                start = max(0, idx - 20)
                hit = text[start:start + 70].replace("\n", " ")
                break
        if hit:
            first_user = next((m["text"] for m in d.get("display", [])
                               if m.get("role") == "user"), "")
            out.append({
                "id": d.get("id", p.stem),
                "title": d.get("title") or first_user[:24] or "新会话",
                "snippet": hit,
            })
        if len(out) >= limit:
            break
    return out


def preview_text(rel: str) -> dict:
    """把产出物转成可读内容：图片给 URL，office 文档抽文字。"""
    target = (ROOT / rel).resolve()
    if not str(target).startswith(str(ROOT.resolve())) or not target.is_file():
        return {"kind": "error", "error": "文件不存在"}
    ext = target.suffix.lower()
    if ext in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}:
        return {"kind": "image", "url": "/api/file?path=" + rel}
    if _ingest is None:
        return {"kind": "unsupported", "error": "解析器不可用（scripts/ingest.py 导入失败）"}
    try:
        text, kind = _ingest.read_any(target)
    except ValueError as exc:
        return {"kind": "unsupported", "error": str(exc)}
    except Exception as exc:
        return {"kind": "unsupported", "error": f"{type(exc).__name__}: {exc}"}
    return {"kind": "text", "type": kind, "chars": len(text), "text": text[:20000]}


def main() -> int:
    ap = argparse.ArgumentParser(description="文档工厂 Agent 本地界面")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    # 首次运行（clone 下来 data/ 是空的）先补齐 seed 里的模板与档案
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import bootstrap as _bootstrap  # type: ignore
        made = _bootstrap.bootstrap()
        if made:
            print(f"首次运行：已初始化 {len(made)} 项（模板/档案/目录）")
    except Exception as exc:
        print(f"初始化跳过：{type(exc).__name__}: {exc}")

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{httpd.server_port}"
    print(f"文档工厂 Agent 已启动：{url}")
    print(f"  项目目录：{ROOT}")
    print(f"  模型：{'已配置（' + core.load_config()['model'] + '）' if core.online() else '未配置 → 本地规则模式'}")
    print("  Ctrl+C 停止")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
