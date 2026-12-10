import hashlib
import json
import subprocess
import shutil
import sys
import tempfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.shared import Cm
from openpyxl import load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from pptx import Presentation

REPO = Path(__file__).resolve().parent.parent
workspace = tempfile.TemporaryDirectory()
ROOT = Path(workspace.name)
for directory in ("agent", "scripts", "seed", "skills", "plugins"):
    shutil.copytree(REPO / directory, ROOT / directory,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "scripts")]
import core
import server

def cli(*args):
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")

def round_trip(name, source, original):
    sha = hashlib.sha256(source.read_bytes()).digest()
    compiled = cli("scripts/compile.py", "create", "--name", name, "--source", str(source),
                   "--pair", original + "=项目名")
    assert hashlib.sha256(source.read_bytes()).digest() == sha, "原件被改动"
    if compiled.returncode:
        raise AssertionError(compiled.stderr or compiled.stdout)
    output = source.with_stem(source.stem + "-output")
    generated = cli("scripts/factory.py", "new", name, "--explicit-only",
                    "--set", "项目名=鹭岛交付测试", "--out", str(output))
    assert generated.returncode == 0 and "结论：通过" in generated.stdout, generated.stdout + generated.stderr
    return output

def verify_formats(name, checks):
    print(name, json.dumps(checks, ensure_ascii=False))
    assert all(checks.values()), checks


def modified_parts(source, generated):
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(generated) as after:
        assert set(before.namelist()) == set(after.namelist())
        return {name for name in before.namelist() if before.read(name) != after.read(name)}

def office_checks(folder):
    wd = Document()
    wd.sections[0].left_margin = Cm(3.1)
    wd.sections[0].header.paragraphs[0].text = "云杉设备服务中心（虚构）"
    wd.sections[0].footer.paragraphs[0].text = "文档编号 QA-015"
    para = wd.add_paragraph()
    para.add_run("交付项目：")
    para.add_run("竹海").bold = True
    para.add_run("迁移").bold = True
    para.add_run("（内部评审）").italic = True
    tab = wd.add_table(rows=2, cols=2)
    tab.cell(0, 0).merge(tab.cell(0, 1)).text = "验收清单"
    tab.cell(1, 0).text = "版本"
    tab.cell(1, 1).text = "V1"
    wp = folder / "办公交付单.docx"
    wd.save(wp)
    new = round_trip("交付单样本", wp, "竹海迁移")
    if new:
        doc = Document(new)
        p = doc.paragraphs[0]
        verify_formats("Word", {
            "只改到正文部件": modified_parts(wp, new) == {"word/document.xml"},
            "文字正确": p.text == "交付项目：鹭岛交付测试（内部评审）",
            "变量加粗": any("鹭岛交付测试" in r.text and r.bold for r in p.runs),
            "旁边斜体保留": any("内部评审" in r.text and r.italic for r in p.runs),
            "页眉页脚页边距表格保留": doc.sections[0].left_margin == wd.sections[0].left_margin
            and doc.sections[0].header.paragraphs[0].text == wd.sections[0].header.paragraphs[0].text
            and doc.sections[0].footer.paragraphs[0].text == wd.sections[0].footer.paragraphs[0].text
            and doc.tables[0].cell(0, 1).text == "验收清单"
        })

    orig_x = ROOT / "seed" / "templates" / "报销单" / "source.xlsx"
    wb = load_workbook(orig_x)
    ws = wb.create_sheet("项目对账")
    ws.append(["项目", "金额"])
    ws.append(["竹海迁移", 386.5])
    ws.append(["资料归档", 52.8])
    ws["D1"] = "=SUM(B2:B3)"
    ws["D2"] = '=COUNTIF(A2:A3,"竹海迁移")'
    ws["B2"].number_format = "0.00"
    ws.freeze_panes = "B2"
    ws.merge_cells("A5:B5")
    ws.conditional_formatting.add("B2:B3", CellIsRule(operator="greaterThan", formula=["100"],
                                  fill=PatternFill("solid", fgColor="00FFAA00")))
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    ws.add_chart(chart, "F2")
    xp = folder / "部门对账.xlsx"
    wb.save(xp)
    wb.close()
    new = round_trip("对账样本", xp, "竹海迁移")
    if new:
        check = load_workbook(new)
        out = check["项目对账"]
        verify_formats("Excel", {
            "只改到目标工作表和样式": modified_parts(xp, new) == {"xl/worksheets/sheet2.xml", "xl/styles.xml"},
            "缩排且未改列宽或邻格样式": out["A2"].alignment.shrinkToFit is True
            and out.column_dimensions["A"].width == ws.column_dimensions["A"].width
            and out["A3"].style_id == ws["A3"].style_id,
            "文字正确": out["A2"].value == "鹭岛交付测试",
            "求和公式和数字格式保留": out["D1"].value == "=SUM(B2:B3)" and out["B2"].number_format == "0.00",
            "含同名文字的公式未修改": out["D2"].value == '=COUNTIF(A2:A3,"竹海迁移")',
            "保留冻结窗格合并图表及条件格式": out.freeze_panes == "B2"
            and "A5:B5" in out.merged_cells and len(out._charts) == 1 and len(out.conditional_formatting) == 1,
        })
        check.close()
        longer = cli("scripts/factory.py", "new", "对账样本", "--explicit-only",
                     "--set", "项目名=" + "交付长文本" * 8, "--out", str(folder / "长文本.xlsx"))
        assert longer.returncode == 0 and "版式复核：" in longer.stdout, longer.stdout + longer.stderr

    ppt = Presentation(ROOT / "seed" / "templates" / "项目汇报" / "source.pptx")
    title = ppt.slides[0].shapes.title
    p = title.text_frame.paragraphs[0]
    p.clear()
    p.add_run().text = "竹海"
    p.add_run().text = "迁移"
    p.add_run().text = "阶段汇报"
    pp = folder / "例会汇报.pptx"
    ppt.save(pp)
    new = round_trip("汇报样本", pp, "竹海迁移")
    if new:
        pr = Presentation(new)
        out_title = pr.slides[0].shapes.title
        verify_formats("PPT", {
            "只改到第一张幻灯片": modified_parts(pp, new) == {"ppt/slides/slide1.xml"},
            "文字正确": out_title.text == "鹭岛交付测试阶段汇报",
            "页数和占位符位置保留": len(pr.slides) == len(ppt.slides)
            and (out_title.left, out_title.top, out_title.width, out_title.height)
            == (title.left, title.top, title.width, title.height)
        })

def model_check():
    requested = []
    key = "acceptance-placeholder"
    class Model(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def write_body(self, data, kind):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            assert self.path == "/v1/models"
            assert self.headers["Authorization"] == "Bearer " + key
            self.write_body(b'{"data":[{"id":"local-acceptance"}]}', "application/json")
        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            assert self.headers["Authorization"] == "Bearer " + key
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert req["model"] == "local-acceptance" and req["stream"]
            requested.append(req)
            if not any(m["role"] == "tool" for m in req["messages"]):
                values = {"姓名":"云杉测试员","部门":"交付组","事由":"模拟验收","开始日期":"2027-01-18","结束日期":"2027-01-19"}
                arg = json.dumps({"template":"请假条","values":values}, ensure_ascii=False)
                pieces = [{"tool_calls":[{"index":0,"id":"test-1","function":{"name":"generate_document","arguments":arg[:18]}}]},
                          {"tool_calls":[{"index":0,"function":{"arguments":arg[18:]}}]}]
            else:
                assert any("校验：通过" in m.get("content", "") for m in req["messages"] if m["role"] == "tool")
                pieces = [{"content":"验收文档"}, {"content":"已生成。"}]
            chunks = [{"choices":[{"delta":d}]} for d in pieces]
            out = "".join("data: " + json.dumps(c, ensure_ascii=False) + "\n\n" for c in chunks)
            self.write_body((out + "data: [DONE]\n\n").encode(), "text/event-stream")
    mock = ThreadingHTTPServer(("127.0.0.1",0), Model)
    thread = threading.Thread(target=mock.serve_forever, daemon=True)
    thread.start()
    address = f"http://127.0.0.1:{mock.server_port}/v1"
    try:
        models = server._list_models(address, key)
        assert "local-acceptance" in json.dumps(models)
        with patch.object(core, "load_config", return_value={"base_url":address,"api_key":key,"model":"local-acceptance"}):
            events = []
            core.run_turn({}, "请为云杉测试员生成模拟验收请假条", [], events.append)
        assert len(requested) == 2, events
        assert any(event["type"] == "tool" and "校验：通过" in event["result"] for event in events), events
        assert "".join(e["text"] for e in events if e["type"] == "delta") == "验收文档已生成。"
        print("模型模拟接入通过：发现模型、分段流式工具参数、离线生成、结果回传、流式回复。")
    finally:
        mock.shutdown()
        mock.server_close()
        thread.join()

with workspace:
    assert cli("scripts/bootstrap.py").returncode == 0
    office_checks(ROOT)
    model_check()
