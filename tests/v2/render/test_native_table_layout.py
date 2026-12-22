"""Native runtime rendering must keep tables readable without MRP_PANDOC wrappers."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.render import docx as docx_engine
from mrp.engine.render.layout import inspect_docx_structure
from mrp.resources import resource_as_file
from tests.v2.engine_helpers import make_project

LONG_TABLE_MARKDOWN = """# 模型比较与预测表可读性测试

本测试文档验证原版 Pandoc 输出的长模型标识、月初日期与小数在运行时内完成排版。

表：各候选方法的滚动回测误差与入选结果

| 模型标识 | 方法类型 | 回测状态 | MAE（千人） | RMSE（千人） | MAPE（%） | MASE |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| naive | naive | succeeded | 63.7705 | 82.0426 | 16.3458 | 2.4660 |
| seasonal_naive | seasonal_naive | succeeded | 38.6831 | 42.5500 | 10.4008 | 1.4959 |
| hw_additive | holt_winters | succeeded | 19.5394 | 24.4097 | 5.2140 | 0.7556 |
| hw_multiplicative | holt_winters | succeeded | 15.8519 | 19.3748 | 4.1840 | 0.6130 |
| sarima_airline_raw | sarima | succeeded | 17.2700 | 21.7178 | 4.6048 | 0.6678 |

表：入选模型对下一年的最终点预测与区间

| 模型标识 | 预测月份 | 点预测 | 80%下界 | 95%下界 | 80%上界 | 95%上界 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| hw_multiplicative | 1961-01-01 | 445.2000 | 431.7000 | 424.5000 | 458.8000 | 465.9000 |
| hw_multiplicative | 1961-12-01 | 460.4000 | 413.5000 | 388.7000 | 507.3000 | 532.1000 |
"""


class NativeTableStyleTests(unittest.TestCase):
    def test_all_reference_templates_define_pandoc_compatibility_styles(self) -> None:
        for name in (
            "reference.docx",
            "reference-academic.docx",
            "reference-professional.docx",
            "reference-questionnaire.docx",
        ):
            with self.subTest(template=name):
                with resource_as_file(f"assets/{name}") as path:
                    self.assertEqual(path.name, name)
                    document = Document(str(path))
                    for style_name in ("Compact", "CaptionedFigure", "ImageCaption"):
                        self.assertIn(style_name, document.styles)
                    self.assertEqual(document.styles["Compact"].base_style.name, "Normal")

    def test_undefined_style_is_rejected_then_repaired_on_the_unregistered_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "raw.docx"
            document = Document()
            paragraph = document.add_paragraph("原版输出占位")
            ppr = paragraph._p.get_or_add_pPr()
            style = OxmlElement("w:pStyle")
            style.set(qn("w:val"), "Compact")
            ppr.insert(0, style)
            document.save(str(path))
            with self.assertRaises(MrpError) as raised:
                docx_engine.validate_docx(path)
            self.assertEqual(raised.exception.code, ErrorCode.RENDER_VALIDATION_FAILED)
            self.assertIn("Compact", raised.exception.details["undefined_styles"])
            metrics = docx_engine.finalize_docx_layout(path)
            self.assertGreaterEqual(metrics["compatibility_styles_added"], 1)
            validated = docx_engine.validate_docx(path)
            self.assertEqual(validated["undefined_styles"], [])


class NativeReportLayoutTests(unittest.TestCase):
    def test_stock_pandoc_renders_wide_tables_readable_and_real_layout_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", title="原生渲染表格测试", mode="full-survey")
            source = Path(directory) / "model-table.md"
            source.write_text(LONG_TABLE_MARKDOWN, encoding="utf-8", newline="\n")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("MRP_PANDOC", None)
                rendered = commands.render_command(
                    project, kind="research-design", input_value=str(source)
                )
            validation = rendered["docx_validation"]
            self.assertEqual(validation["undefined_styles"], [])
            self.assertGreater(validation["defined_styles"], 0)
            deliverable = rendered["deliverable"]
            path = project / deliverable["path"]
            document = Document(str(path))
            self.assertIn("Compact", document.styles)
            self.assertEqual(len(document.tables), 2)
            info = inspect_docx_structure(path)
            for index, table in enumerate(info["tables"]):
                self.assertEqual(table["columns"], 7, index)
                grid = table["grid_twips"]
                self.assertEqual(sum(grid), docx_engine._section_text_width_twips(document))
                self.assertGreater(grid[0], grid[3], (index, grid))
                self.assertGreaterEqual(grid[0], len("hw_multiplicative") * 100 + 180, (index, grid))
                self.assertGreaterEqual(grid[1], 1000, (index, grid))
                self.assertGreater(max(grid) - min(grid), 500, (index, grid))
                self.assertLessEqual(max(grid), 2200, (index, grid))
                for token in table["tokens"]:
                    if len(token) >= 6 and token.replace(".", "").isdigit():
                        self.assertLessEqual(len(token) * 100 + 180, max(grid), (index, token))
            for table in document.tables:
                for row in table.rows:
                    self.assertIsNotNone(row._tr.trPr.find(qn("w:cantSplit")))
            captions = [p for p in document.paragraphs if p.text.strip().startswith("表：")]
            self.assertEqual(len(captions), 2)
            for caption in captions:
                self.assertTrue(caption.paragraph_format.keep_with_next)
                self.assertTrue(caption.paragraph_format.keep_together)

            checked = commands.layout_check_command(project, deliverable=deliverable["id"])
            report = checked["layout_report_document"]
            checks = {item["id"]: item for item in report["checks"]}
            self.assertTrue(checked["passed"], [item for item in report["checks"] if not item["ok"]])
            self.assertTrue(checks["table_tokens_unbroken"]["ok"])
            detail = checks["table_tokens_unbroken"]["detail"]
            self.assertIn("完整可读", detail)
            self.assertIn("种带符号长标识", detail)
            self.assertIn("次出现", detail)
            self.assertGreaterEqual(len(report["pages"]), 1)


if __name__ == "__main__":
    unittest.main()
