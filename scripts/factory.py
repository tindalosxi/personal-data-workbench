#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文档工厂统一入口 —— 一条命令走完"预填 → 生成 → 校验 → 记账"。

为什么要有它
------------
模板目录里的 render.py 只管填槽，不解决三件事：
1. 姓名、部门明明在 profile 里，却每次都要手打；
2. 保留上次填写的内容，便于重复生成同类文档；
3. 生成完忘了跑 verify.py —— 于是"一模一样"成了口头承诺。

这个脚本把这三件事绑在一起：缺字段就一次问完，字段齐了就生成 + 校验 + 记住，
下次同模板只改必要的字段。

用法
----
    python scripts/factory.py list                         # 有哪些模板
    python scripts/factory.py profile                      # 我的档案填了多少
    python scripts/factory.py profile-set 姓名=王五 部门=市场部   # 直接写档案（敏感项拒收）
    python scripts/factory.py ask   <模板>                 # 只列字段表，不生成
    python scripts/factory.py new   <模板> --set 姓名=王五 --set 事由=家中有事 ...
    python scripts/factory.py new   <模板> --json 字段.json
    python scripts/factory.py check <模板> <文件>
    python scripts/factory.py layout-check <模板> <文件> --expect-text "需要完整显示的文字"
    python scripts/factory.py baseline <模板>              # 重新抽结构指纹

退出码：0 成功；1 生成/校验失败；2 用法错；3 缺必填字段（字段表已打印）
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import date as _date
from pathlib import Path

# 加载模板 render.py 时不要往模板目录里写 __pycache__，模板目录要保持干净
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TEMPLATES = DATA / "templates"
BASELINES = DATA / "baselines"
PROFILE = DATA / "profile" / "me.md"
STATE = DATA / "state" / "last_values.json"
VERIFY = ROOT / "scripts" / "verify.py"

# 由 render.py 计算出来的字段，不用问用户
COMPUTED = {"天数", "天数_表格", "周期", "合计小写", "合计大写"}


# ---------------------------------------------------------------- 读取

def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def parse_md_table(text: str) -> dict[str, str]:
    """把 me.md 里的两列表格读成 dict，跳过 [待填] 和分隔行。"""
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|") or s.count("|") < 2:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        key, val = cells[0], cells[1]
        if not key or key in ("字段", "项", "场景") or re.fullmatch(r"[-: ]+", key):
            continue
        if not val or "待填" in val:
            continue
        out[key] = val
    return out


def load_profile() -> dict[str, str]:
    return parse_md_table(read_text(PROFILE))


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def find_template(name: str) -> Path:
    for d in sorted(TEMPLATES.iterdir()):
        if not d.is_dir():
            continue
        meta_file = d / "fields.json"
        if not meta_file.is_file():
            continue
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if d.name == name or meta.get("template") == name:
            return d
    raise SystemExit(f"找不到模板：{name}（用 factory.py list 看有哪些）")


def load_meta(tpl_dir: Path) -> dict:
    return json.loads((tpl_dir / "fields.json").read_text(encoding="utf-8"))


def fields_of(meta: dict) -> list[dict]:
    return sorted(meta.get("fields", []), key=lambda f: f.get("order", 99))


# ---------------------------------------------------------------- 预填

def resolve(meta: dict, explicit: dict, *, use_saved: bool = True) -> tuple[dict, dict, list[dict]]:
    """按 命令行 > 上次 > profile > 模板默认 的优先级算出本次取值。

    返回 (values, sources, missing)。
    """
    profile = load_profile() if use_saved else {}
    last = load_state().get(meta.get("template") or "", {}) if use_saved else {}
    values: dict[str, str] = {}
    sources: dict[str, str] = {}
    missing: list[dict] = []

    for f in fields_of(meta):
        name = f["name"]
        if name in COMPUTED:
            continue

        value = None
        source = ""
        if explicit.get(name) not in (None, ""):
            value, source = explicit[name], "命令行"
        elif last.get(name) not in (None, ""):
            value, source = last[name], "上次填过"
        else:
            pk = f.get("profile_field") or name
            if profile.get(pk):
                value, source = profile[pk], f"profile/{pk}"
            elif f.get("default") not in (None, "", "今天"):
                value, source = f["default"], "模板默认"

        if value in (None, ""):
            # 落在今天 / 由脚本推导的字段（填写日期、周期、合计…）交给 render 自动填
            auto_hint = str(f.get("default_from") or "")
            if "今天" in auto_hint or f.get("default") == "今天":
                continue
            if f.get("required"):
                missing.append(f)
            continue
        values[name] = value
        sources[name] = source

    # 命令行里给了计算字段（如合计大写），也照传
    for name in COMPUTED:
        if explicit.get(name) not in (None, ""):
            values[name] = explicit[name]
            sources[name] = "命令行"

    return values, sources, missing


def print_field_table(meta: dict, values: dict, sources: dict, missing: list[dict]) -> None:
    missing_names = {m["name"] for m in missing}
    print(f"\n模板：{meta.get('template')}　输出：{meta.get('output_pattern', '?')}")
    print("\n| 字段 | 必填 | 本次取值 | 来源 | 示例 |")
    print("|---|---|---|---|---|")
    for f in fields_of(meta):
        name = f["name"]
        if name in COMPUTED:
            continue
        if name in missing_names:
            got, src = "**缺**", "—"
        else:
            got = str(values.get(name, "")) or "（自动）"
            src = sources.get(name, "自动计算")
        req = "是" if f.get("required") else ""
        example = str(f.get("example", "") or "")
        print(f"| {f.get('label') or name}（{name}） | {req} | {got} | {src} | {example} |")

    if missing:
        print("\n还缺这几项，一次给全：")
        for m in missing:
            print(f"  --set {m['name']}=<{m.get('label') or m['name']}>")
        print("\n例：python scripts/factory.py new "
              f"{meta.get('template')} " +
              " ".join(f"--set {m['name']}=…" for m in missing))


# ---------------------------------------------------------------- 渲染 / 校验

def load_render(tpl_dir: Path):
    path = tpl_dir / "render.py"
    if not path.is_file():
        raise SystemExit(f"模板缺 render.py：{path}")
    spec = importlib.util.spec_from_file_location(f"render_{tpl_dir.name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def run_verify(template: str, produced: Path, allow_row_change: bool = False) -> int | None:
    baseline = BASELINES / f"{template}.json"
    if not baseline.is_file():
        print(f"! 没有基线 {baseline.name}，跳过结构校验（先跑 factory.py baseline {template}）")
        return None
    cmd = [sys.executable, str(VERIFY), "check", str(baseline), str(produced)]
    if allow_row_change:
        cmd.append("--allow-row-change")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(proc.stdout.strip())
    if proc.returncode != 0:
        print(proc.stderr.strip(), file=sys.stderr)
    return proc.returncode


# ---------------------------------------------------------------- 命令

def cmd_list() -> int:
    print("\n| 模板 | 类型 | 槽位 | 必填 | 状态 | 说明 |")
    print("|---|---|---|---|---|---|")
    for d in sorted(TEMPLATES.iterdir()):
        if not d.is_dir():
            continue
        meta_file = d / "fields.json"
        if not meta_file.is_file():
            continue
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        fields = fields_of(meta)
        src = next((d.glob("source.*")), None)
        state = "可生成" if (d / "render.py").is_file() else "缺 render.py"
        demo = "（演示样板）" if d.name.startswith("_") else ""
        print(f"| {meta.get('template')} | {src.suffix.lstrip('.') if src else '?'} "
              f"| {len(fields)} | {sum(1 for f in fields if f.get('required'))} "
              f"| {state}{demo} | {d.name} |")
    print("\n生成：python scripts/factory.py new <模板> --set 键=值 …")
    return 0


def cmd_profile() -> int:
    text = read_text(PROFILE)
    total = filled = 0
    section = ""
    skip_sections = ("更新记录", "高频事实")
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
            continue
        if any(k in section for k in skip_sections):
            continue
        if not s.startswith("|") or s.count("|") < 2:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2 or not cells[0] or re.fullmatch(r"[-: ]+", cells[0]):
            continue
        if cells[0] in ("字段", "项", "场景"):
            continue
        total += 1
        if cells[1] and "待填" not in cells[1]:
            filled += 1
    print(f"profile/me.md：{filled}/{total} 项已填")
    if filled == 0:
        print("提示：先填姓名、单位全称、部门，生成文档时才会自动带出来。")
        print("      填法：直接编辑 data/profile/me.md 的表格，或让 agent 帮你填。")
    return 0


SENSITIVE_KEY = re.compile(r"身份证|银行卡|密码|薪资|工资|住址|家庭住址|护照")


def cmd_profile_set(pairs: dict[str, str], dry_run: bool) -> int:
    """按 键=值 改写 me.md 的表格。敏感字段拒收，指向 secrets.md。"""
    if not pairs:
        print("用法：factory.py profile-set 姓名=王五 部门=市场部 [--dry-run]",
              file=sys.stderr)
        return 2

    text = read_text(PROFILE)
    if not text:
        print(f"找不到或读不到 {PROFILE}", file=sys.stderr)
        return 1
    lines = text.splitlines()

    updated, unknown, refused = [], [], []
    for key, val in pairs.items():
        if SENSITIVE_KEY.search(key):
            refused.append(key)
            continue
        hit = False
        for i, line in enumerate(lines):
            m = re.match(r"^\|\s*([^|]+?)\s*\|", line)
            if not m or m.group(1).strip() != key:
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            parts[2] = f" {val} "
            lines[i] = "|".join(parts)
            hit = True
            updated.append((key, val))
            break
        if not hit:
            unknown.append(key)

    if dry_run:
        for k, v in updated:
            print(f"[dry-run] {k} → {v}")
        if refused:
            print(f"[dry-run] 拒收（敏感，应进 secrets.md）：{'、'.join(refused)}")
        if unknown:
            print(f"[dry-run] 表里没有这些字段：{'、'.join(unknown)}（需手工加一行）")
        return 0 if updated and not unknown and not refused else 3

    # 更新记录追加一行
    if updated:
        today = _date.today().isoformat()
        changed = "、".join(k for k, _ in updated)
        try:
            idx = next(i for i, l in enumerate(lines) if l.strip() == "## 更新记录")
            last = idx
            for j in range(idx + 1, len(lines)):
                if lines[j].strip().startswith("|"):
                    last = j
                elif lines[j].strip() == "" and last > idx:
                    break
            lines.insert(last + 1, f"| {today} | factory profile-set：{changed} |")
        except StopIteration:
            pass
        PROFILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    for k, v in updated:
        print(f"已写入 {k} = {v}")
    if refused:
        print(f"拒收（敏感项）：{'、'.join(refused)} —— 请写 data/profile/secrets.md，那份不进上下文。")
    if unknown:
        print(f"表里没有这些字段：{'、'.join(unknown)} —— 打开 data/profile/me.md 手工加一行。")
    if updated:
        print("下次生成文档时就会自动带上这些值。")
    return 0 if updated and not unknown and not refused else 1


def cmd_ask(template: str) -> int:
    tpl_dir = find_template(template)
    meta = load_meta(tpl_dir)
    values, sources, missing = resolve(meta, {})
    print_field_table(meta, values, sources, missing)
    return 3 if missing else 0


def template_form(template: str) -> dict:
    directory = find_template(template)
    meta = load_meta(directory)
    name = meta.get("template") or template
    last = load_state().get(name, {})
    shipped = ROOT / "seed" / "templates" / directory.name / "fields.json"
    examples = {}
    if shipped.is_file():
        examples = {field["name"]: field.get("example")
                    for field in fields_of(load_meta(shipped.parent))}
    forbidden = meta.get("forbidden", [])
    fields = []
    for field in fields_of(meta):
        key = field["name"]
        if key in COMPUTED or "今天" in str(field.get("default_from") or field.get("default") or ""):
            continue
        example = field.get("example")
        if example is not None and any(word and word in str(example) for word in forbidden):
            example = examples.get(key)
            if any(word and word in str(example) for word in forbidden):
                example = None
        fields.append({
            "name": key, "label": field.get("label") or key,
            "type": field.get("type", "string"), "required": bool(field.get("required")),
            "example": example, "previous": last.get(key),
        })
    return {"name": name, "fields": fields}


def cmd_new(template: str, explicit: dict, out: str | None,
            allow_row_change: bool, no_verify: bool, explicit_only: bool = False) -> int:
    tpl_dir = find_template(template)
    meta = load_meta(tpl_dir)
    name = meta.get("template") or tpl_dir.name

    if explicit_only and set(explicit) - {f["name"] for f in fields_of(meta)}:
        print("包含模板未定义的字段，请查阅模板字段后重试。", file=sys.stderr)
        return 2
    values, sources, missing = resolve(meta, explicit, use_saved=not explicit_only)
    if missing:
        print_field_table(meta, values, sources, missing)
        print("\n→ 没生成任何文件。补上上面几项再来一遍。")
        return 3

    mod = load_render(tpl_dir)
    try:
        produced = mod.build(values, Path(out) if out else None)
    except (ValueError, FileNotFoundError) as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        return 1

    print(f"\n已生成：{produced}")

    code = None if no_verify else run_verify(name, Path(produced), allow_row_change)

    if code in (0, None):
        state = load_state()
        keep = {f["name"]: values[f["name"]] for f in fields_of(meta)
                if f["name"] in values and f["name"] not in COMPUTED}
        state[name] = keep
        save_state(state)

    print("\n— 交付说明 —")
    print(f"模板：{name}　文件：{produced.name}")
    used = "、".join(f"{k}={v}" for k, v in values.items()
                    if sources.get(k) != "命令行")
    print(f"默认/预填值：{used or '无（全部由命令行指定）'}")
    auto = [k for k in values if k in COMPUTED]
    if auto:
        print(f"自动计算：{'、'.join(auto)}")
    if code is None:
        print("校验：未执行")
    elif code == 0:
        print("校验：通过（verify.py 退出码 0）")
    else:
        print("校验：未通过 —— 这个文件不能交付，按上面的 FAIL 修。")
    return code or 0


def cmd_check(template: str, target: str) -> int:
    tpl_dir = find_template(template)
    name = load_meta(tpl_dir).get("template") or tpl_dir.name
    return 0 if run_verify(name, Path(target)) == 0 else 1


def cmd_baseline(template: str) -> int:
    tpl_dir = find_template(template)
    meta = load_meta(tpl_dir)
    name = meta.get("template") or tpl_dir.name
    sources = list(tpl_dir.glob("source.*"))
    if not sources:
        print("模板目录里没有 source.*", file=sys.stderr)
        return 1
    baseline = BASELINES / f"{name}.json"
    cmd = [sys.executable, str(VERIFY), "snapshot", str(sources[0]), str(baseline)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(proc.stdout.strip())
    if proc.returncode != 0:
        print(proc.stderr.strip(), file=sys.stderr)
        return 1
    # 把 fields.json 的 forbidden 合并进基线，verify.py 才有拦截名单
    data = json.loads(baseline.read_text(encoding="utf-8"))
    forbidden = sorted(set(data.get("forbidden", [])) | set(meta.get("forbidden", [])))
    data["forbidden"] = forbidden
    baseline.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"基线已更新：{baseline.relative_to(ROOT)}")
    print(f"  禁用词 {len(forbidden)} 个：{'、'.join(forbidden) if forbidden else '（无）'}")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2

    cmd, rest = argv[0], argv[1:]

    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0

    flags = {a for a in rest if a.startswith("--")}
    positional = [a for a in rest if not a.startswith("--")]

    if cmd == "list":
        return cmd_list()
    if cmd == "profile":
        return cmd_profile()
    if cmd == "profile-set":
        pairs: dict[str, str] = {}
        for a in rest:
            if "=" in a and not a.startswith("--"):
                k, v = a.split("=", 1)
                pairs[k.strip()] = v.strip()
        return cmd_profile_set(pairs, "--dry-run" in flags)
    if cmd == "ask":
        if len(positional) != 1:
            print("用法：factory.py ask <模板>", file=sys.stderr)
            return 2
        return cmd_ask(positional[0])
    if cmd == "baseline":
        if len(positional) != 1:
            print("用法：factory.py baseline <模板>", file=sys.stderr)
            return 2
        return cmd_baseline(positional[0])
    if cmd == "check":
        if len(positional) != 2:
            print("用法：factory.py check <模板> <文件>", file=sys.stderr)
            return 2
        return cmd_check(positional[0], positional[1])
    if cmd == "layout-check":
        from layout_check import check_layout

        parser = argparse.ArgumentParser(prog="factory.py layout-check")
        parser.add_argument("template", help="模板名")
        parser.add_argument("document", type=Path, help="已生成的 Office 文档")
        parser.add_argument("--expect-text", action="append", default=[], help="在 PDF 中核对完整文字，可重复传入")
        options = parser.parse_args(rest)
        if any(not text.strip() for text in options.expect_text):
            parser.error("--expect-text 不能为空")
        try:
            directory = find_template(options.template)
            source = directory / load_meta(directory)["source"]
            findings = check_layout(source, options.document, options.expect_text)
        except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            print(f"无法检查版式。{exc}", file=sys.stderr)
            return 2
        for finding in findings:
            print("需复核  " + finding)
        if findings:
            return 1
        print(f"PDF 页数、纸张尺寸和方向一致，已核对 {len(options.expect_text)} 项指定文字。")
        return 0
    if cmd == "new":
        if not rest or rest[0].startswith("--"):
            print("用法：factory.py new <模板> --set 键=值 …", file=sys.stderr)
            return 2
        template_name = rest[0]
        explicit: dict = {}
        args = rest[1:]
        i = 0
        out = None
        while i < len(args):
            a = args[i]
            if a == "--set":
                i += 1
                if i >= len(args) or "=" not in args[i]:
                    print("--set 后面要跟 键=值", file=sys.stderr)
                    return 2
                k, v = args[i].split("=", 1)
                explicit[k.strip()] = v.strip()
            elif a.startswith("--set="):
                k, v = a[6:].split("=", 1)
                explicit[k.strip()] = v.strip()
            elif a == "--json":
                i += 1
                path = Path(args[i])
                explicit.update(json.loads(path.read_text(encoding="utf-8")))
            elif a == "--out":
                i += 1
                out = args[i]
            elif a.startswith("--"):
                pass  # --no-verify / --allow-row-change 走 flags
            i += 1
        return cmd_new(template_name, explicit, out,
                       "--allow-row-change" in flags, "--no-verify" in flags,
                       "--explicit-only" in flags)

    print(f"未知命令：{cmd}\n", file=sys.stderr)
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
