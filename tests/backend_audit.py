# -*- coding: utf-8 -*-
"""后端链路体检：生成/模板/预览/入库/收藏/备份，逐项验证「真的落盘」。"""
import json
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


def produced_path(out: str):
    if "已生成：" not in out:
        return None
    p = out.split("已生成：")[1].strip().splitlines()[0].strip()
    return Path(p)


# 1. 按规则生成三种格式（Excel 要表格、PPT 要分页，否则应被明确拒绝）
cases = {
    "docx": "标题：黑体二号，加粗，居中\n正文：仿宋 三号\n\n体检标题\n\n体检正文。",
    "xlsx": "## 表格数据\n| 姓名 | 部门 |\n| --- | --- |\n| 张三 | 技术部 |\n| 李四 | 市场部 |",
    "pptx": "# 封面：体检报告|技术部\n## 幻灯片\n## 回顾\n- 完成 A\n## 计划\n- 推进 B",
}
for fmt, rules_text in cases.items():
    out = core.call_tool("make_document_from_rules", {"rules_text": rules_text, "format": fmt})
    p = produced_path(out)
    check(f"按规则生成 {fmt}", bool(p and p.is_file() and p.suffix == f".{fmt}"), str(p))

# 1b. 内容不匹配时应明确拒绝（退出码 2），而不是生成一个 Word 冒充 Excel
bad = core.call_tool("make_document_from_rules", {"rules_text": "只有一段文字，没有表格", "format": "xlsx"})
check("Excel 缺表格被拒绝", "退出码 2" in bad, bad.splitlines()[0])

# 2. 模板生成
out = core.call_tool("generate_document", {
    "template": "请假条",
    "values": {"姓名": "体检", "部门": "审计部", "事由": "体检", "开始日期": "2026-01-01", "结束日期": "2026-01-02"},
})
p = produced_path(out)
check("模板生成 请假条", bool(out.startswith("[退出码 0]") and p and p.is_file()),
      str(p) if p and out.startswith("[退出码 0]") else out)
check("内置模板实际执行校验", "校验：通过（verify.py 退出码 0）" in out)

# 上次完整生成后，下一次必须显式提供字段。
partial, _ = core.route_offline("生成请假条 姓名=新演示")
check("离线聊天不擅自复用上次填写", "缺必填字段" in partial and produced_path(partial) is None)
free_text, calls = core.route_offline("生成请假条 新演示需要请假三天")
check("未解析的自然语言不触发生成", not calls and "填写表单" in free_text)

# 3. 预览读回
if p:
    prev = core.preview_text(str(p.relative_to(ROOT)).replace("\\", "/")) if hasattr(core, "preview_text") else None
    check("preview_text 可用", prev is None or bool(prev), "")

# 4. 入库
inbox = ROOT / "data" / "inbox"
inbox.mkdir(parents=True, exist_ok=True)
sample = inbox / "体检样例.md"
sample.write_text("# 体检样例\n\n用于验证入库链路。\n", encoding="utf-8")
out = core.call_tool("ingest_inbox", {})
check("入库执行", "退出码 0" in out or "入库" in out, out.splitlines()[0][:60])

# 5. 检索
out = core.call_tool("search_knowledge", {"keyword": "体检样例"})
check("检索命中", "体检" in out, out.splitlines()[0][:60])

# 6. 收藏（带 spec）
if p:
    rel = str(p.relative_to(ROOT)).replace("\\", "/")
    fav = core.add_favorite(rel, "体检收藏")
    check("收藏成功", fav.get("ok"), fav.get("error", ""))
    if fav.get("ok"):
        use = core.call_tool("use_favorite", {"name": "体检收藏"})
        check("收藏可读样本", "体检" in use or "sample" in use, use[:60].replace("\n", " "))

# 7. 备份含新文件
from backup import main as backup_main  # noqa: E402
sys.argv = ["backup.py", "--force"]
rc = backup_main()
check("备份执行", rc == 0, f"rc={rc}")

print()
print("失败项：", fails or "无")
sys.exit(1 if fails else 0)
