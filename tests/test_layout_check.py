"""用 LibreOffice 验证打印版式检查。安装可选依赖后运行。"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.shared import Cm
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment
from pptx import Presentation
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import factory
from layout_check import check_layout
from office_pdf import soffice_path


@unittest.skipUnless(soffice_path() and importlib.util.find_spec("pypdf")
                     and importlib.util.find_spec("pdfplumber"),
                     "需要 LibreOffice 和 requirements-layout.txt")
class LayoutTest(unittest.TestCase):
    def test_word_pagination_and_cli_exit_code(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "交付单"
            template.mkdir()
            source = template / "source.docx"
            target = root / "output.docx"
            doc = Document()
            doc.add_paragraph("Delivery validation")
            doc.save(source)
            doc.add_page_break()
            doc.add_paragraph("Second page")
            doc.save(target)
            with patch.object(factory, "TEMPLATES", root):
                (template / "fields.json").write_text('{"template":"交付单","source":"source.docx"}',
                                                       encoding="utf-8")
                self.assertEqual(factory.main(["layout-check", "交付单", str(source),
                                               "--expect-text", "Delivery validation"]), 0)
                self.assertEqual(factory.main(["layout-check", "交付单", str(target)]), 1)
            self.assertIn("生成件的页数和原件不同。", check_layout(source, target, []))

    def test_excel_clipping_and_shrink_to_fit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, clipped, fitted = [root / name for name in ("source.xlsx", "clipped.xlsx", "fitted.xlsx")]
            workbook = Workbook()
            sheet = workbook.active
            sheet.column_dimensions["A"].width = 8
            sheet["A1"] = "竹海迁移"
            sheet["B1"] = 386.5
            workbook.save(source)
            expected = "鹭岛交付测试"
            sheet["A1"] = expected
            workbook.save(clipped)
            sheet["A1"].alignment = Alignment(shrink_to_fit=True)
            workbook.save(fitted)
            workbook.close()
            self.assertTrue(any("未完整提取" in finding
                                for finding in check_layout(source, clipped, [expected])))
            self.assertEqual(check_layout(source, fitted, [expected]), [])
            verified = load_workbook(fitted)
            self.assertEqual(verified.active.column_dimensions["A"].width, 8)
            verified.close()

    def test_powerpoint_paper_geometry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "source.pptx", root / "target.pptx"
            deck = Presentation()
            slide = deck.slides.add_slide(deck.slide_layouts[5])
            slide.shapes.title.text = "Release readiness"
            deck.save(source)
            deck.slide_width = Inches(14)
            deck.save(target)
            problems = check_layout(source, target, ["Release readiness"])
            self.assertEqual(len(problems), 1)
            self.assertIn("尺寸或方向变化", problems[0])

    def test_powerpoint_moved_text_and_new_overlap(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "source.pptx", root / "target.pptx"
            deck = Presentation()
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            first = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
            second = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
            independent = slide.shapes.add_textbox(Inches(1), Inches(4), Inches(4), Inches(1))
            first.text = "Alpha beta"
            second.text = "Delta omega"
            independent.text = "Stable text"
            deck.save(source)
            second.top = first.top
            independent.left = Inches(2)
            deck.save(target)
            findings = check_layout(source, target, [])
            self.assertTrue(any("新增文字框重叠" in item for item in findings), findings)
            self.assertTrue(any("文字发生位移" in item for item in findings), findings)


if __name__ == "__main__":
    unittest.main()
