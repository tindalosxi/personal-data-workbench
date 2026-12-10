# -*- coding: utf-8 -*-
"""第二轮体检：收藏多格式、插件失败、预览 PDF、备份恢复。"""
import sys
from pathlib import Path

sys.path.insert(0, "agent")
sys.path.insert(0, "scripts")
import core  # noqa: E402

ROOT = Path.cwd()
fails = []


def check(name, cond, detail=""):
    print(f"{'✓' if cond else '✗'} {name} {detail}")
    if not cond:
        fails.append(name)


# 1. 收藏 xlsx
rules = "## 表格数据\n| 姓名 | 部门 |\n| --- | --- |\n| 张三 | 技术部 |"
out = core.call_tool("make_document_from_rules", {"rules_text": rules, "format": "xlsx"})
p = None
if "已生成：" in out:
    p = Path(out.split("已生成：")[1].strip().splitlines()[0].strip())
check("生成 xlsx", bool(p and p.is_file()), str(p))
if p:
    r = core.add_favorite(str(p.relative_to(ROOT)).replace("\\", "/"), "体检 Excel 收藏")
    check("收藏 xlsx", r.get("ok"), r.get("error", ""))

# 2. 插件失败要有人话
import json
plug = core.PLUGINS_DIR / "bad-plugin"
plug.mkdir(parents=True, exist_ok=True)
(plug / "plugin.json").write_text(json.dumps({
    "name": "bad_plugin", "description": "故意报错", "entry": "tool.py", "enabled": True,
    "parameters": {"type": "object", "properties": {}},
}, ensure_ascii=False), encoding="utf-8")
(plug / "tool.py").write_text("import sys\nprint('boom', file=sys.stderr)\nsys.exit(3)\n", encoding="utf-8")
res = core.call_tool("bad_plugin", {})
check("插件失败有提示", "退出码 3" in res and "boom" in res, res[:60].replace("\n", " "))

# 3. 预览 PDF（LibreOffice 在才测）
try:
    import server  # noqa: E402
    has_office = server.soffice_path() is not None
except Exception:
    has_office = False
if has_office and p:
    try:
        pdf = server.convert_to_pdf(p)
        check("docx→PDF 预览", Path(pdf).is_file(), str(pdf))
    except Exception as exc:
        check("docx→PDF 预览", False, str(exc)[:80])
else:
    print("- 跳过 PDF 预览（没有 LibreOffice 或没有样本）")

# 4. 备份恢复（恢复前会自动再备份）
import server  # noqa: E402
backups = server._list_backups()
check("有备份可恢复", bool(backups), f"{len(backups)} 份")
if backups:
    target = backups[0]["name"]
    sentinel = ROOT / "data" / "lessons.md"
    before = sentinel.read_text(encoding="utf-8")[:40] if sentinel.is_file() else ""
    r = server._restore_backup(target)
    after = sentinel.read_text(encoding="utf-8")[:40] if sentinel.is_file() else ""
    check("恢复执行", r.get("ok"), r.get("error", ""))
    check("恢复后数据仍在", bool(after), f"{before[:12]}…")

print()
print("失败项：", fails or "无")
sys.exit(1 if fails else 0)
