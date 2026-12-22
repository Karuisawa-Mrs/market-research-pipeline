"""Property and real-render regressions for fair column widths and signed tokens."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

from mrp.engine import commands
from mrp.engine.render import docx as docx_engine
from mrp.engine.render.tokens import unbreakable_tokens
from tests.v2.engine_helpers import make_project


def _widths_for(columns: int, *, long_first: str | None = None) -> list[int]:
    document = Document()
    table = document.add_table(rows=3, cols=columns)
    table.cell(0, 0).text = long_first or "模型标识"
    for column in range(columns):
        if column != 0:
            table.cell(0, column).text = f"列{column}指标"
    for row in range(1, 3):
        table.cell(row, 0).text = long_first or "hw_multiplicative"
        for column in range(1, columns):
            table.cell(row, column).text = "1961-01-01" if column == 1 else "15.8519"
    return docx_engine._readable_column_widths(table, 8845)


SIGNED_MARKDOWN = """# 带符号数值的原生排版回归

下表同时包含显式正号、负数、百分数与日期，用于检查 PDF 文本层没有丢符号或拆词。

表：各候选的变化量与增长率

| 模型标识 | 评估月份 | 变化量 | 增长率 | 相对基线 |
| --- | --- | ---: | ---: | ---: |
| hw_multiplicative | 1961-01-01 | +4.1840 | +6.7890% | +0.1234% |
| seasonal_naive | 1961-02-01 | -0.0031 | -12.3400% | -4.5678% |
| holt_winters_additive | 1961-03-01 | +445.2000 | +0.0000% | -0.0001% |
"""


class SignedTokenizerTests(unittest.TestCase):
    def test_explicit_plus_minus_percent_dates_and_unicode_minus(self) -> None:
        tokens = unbreakable_tokens("+4.1840 -0.0031 −0.0042 +6.7890% -12.3400% hw_multiplicative 1961-01-01 0.1234")
        for token in ("+4.1840", "-0.0031", "-0.0042", "+6.7890%", "-12.3400%", "hw_multiplicative", "1961-01-01", "0.1234"):
            self.assertIn(token, tokens)
        # A separated sign is not absorbed into a numeric token.
        self.assertNotIn("-0.0031", unbreakable_tokens("- 0.0031"))


class WaterFillingWidthTests(unittest.TestCase):
    def test_width_function_terminates_for_many_columns_and_sums_exactly(self) -> None:
        for columns in (1, 2, 7, 18, 19, 20, 32, 64):
            with self.subTest(columns=columns):
                start = time.monotonic()
                widths = _widths_for(columns)
                self.assertLess(time.monotonic() - start, 1.0)
                self.assertEqual(len(widths), columns)
                self.assertTrue(all(isinstance(width, int) and width > 0 for width in widths), widths)
                self.assertEqual(sum(widths), 8845)
                self.assertLessEqual(max(widths) - min(widths), 1 if columns >= 19 else 8845)

    def test_19_and_20_column_documents_finalize_without_hanging(self) -> None:
        for columns in (19, 20):
            with self.subTest(columns=columns), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / f"wide-{columns}.docx"
                document = Document()
                table = document.add_table(rows=2, cols=columns)
                for index in range(columns):
                    table.cell(0, index).text = f"指标{index + 1}"
                    table.cell(1, index).text = f"{index}.1250"
                available = docx_engine._section_text_width_twips(document)
                document.save(str(path))
                start = time.monotonic()
                metrics = docx_engine.finalize_docx_layout(path)
                self.assertLess(time.monotonic() - start, 5.0)
                self.assertEqual(metrics["repaired_tables"], 1)
                # The saved document was reloaded by finalize; inspect it.
                rechecked = Document(str(path)).tables[0]
                grid = [int(col.get(qn("w:w"))) for col in rechecked._tbl.find(qn("w:tblGrid"))]
                self.assertEqual(sum(grid), available)
                self.assertTrue(all(width > 0 for width in grid))

    def test_long_identifier_only_depresses_its_own_column(self) -> None:
        long_name = "seasonal_holt_winters_multiplicative_model_v2"
        widths = _widths_for(7, long_first=long_name)
        self.assertEqual(sum(widths), 8845)
        # Numeric/date columns keep enough width for the longest ordinary token.
        self.assertGreaterEqual(widths[1], len("1961-01-01") * 100 + 180)
        for index in range(2, 7):
            self.assertGreaterEqual(widths[index], len("15.8519") * 100 + 180, widths)
        # The oversized identifier gets the largest share, but cannot consume
        # widths reserved for ordinary columns.
        self.assertEqual(max(range(7), key=lambda index: widths[index]), 0)
        self.assertLess(widths[0], len(long_name) * 100 + 180)

    def test_character_aware_estimate_covers_linux_font_substitution(self) -> None:
        # Measured Linux LibreOffice DejaVu Serif 9pt advances: 134.9333 needs
        # ~859 twips for glyphs; numeric ~753; 40.7354 ~744. The inline font
        # advance table rounds upward and adds the explicit 2x100 cell padding.
        for token, required in (("134.9333", 1063), ("numeric", 955), ("40.7354", 948), ("adoption_intent", 1638)):
            self.assertGreaterEqual(docx_engine._estimated_token_width_twips(token), required, token)
        self.assertEqual(docx_engine._TABLE_CELL_PADDING_TWIPS, 200)
        self.assertLess(docx_engine._estimated_token_width_twips("adoption_intent"), docx_engine._estimated_token_width_twips("a" * 64))
        digest = "d1e43bae3fced46c1574c2f8806722b5313db32a26854e427fd192f230ee2855"
        self.assertLess(
            docx_engine._estimated_token_width_twips(digest),
            docx_engine._token_advance_twips(digest) + docx_engine._TABLE_CELL_PADDING_TWIPS,
        )

    def test_64_char_digest_cells_compact_to_7pt_but_45_char_label_stays_9pt(self) -> None:
        digest = "d1e43bae3fced46c1574c2f8806722b5313db32a26854e427fd192f230ee2855"
        label = "seasonal_holt_winters_multiplicative_model_v2"
        with tempfile.TemporaryDirectory() as directory:
            digest_path = Path(directory) / "digest.docx"
            document = Document()
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "标识"
            table.cell(0, 1).text = "SHA-256"
            table.cell(1, 0).text = "IN-001"
            table.cell(1, 1).text = digest
            document.save(str(digest_path))
            metrics = docx_engine.finalize_docx_layout(digest_path)
            self.assertEqual(metrics["compact_long_token_cells"], 1)
            reloaded = Document(str(digest_path)).tables[0]
            self.assertTrue(all(run.font.size == Pt(7.0) for paragraph in reloaded.cell(1, 1).paragraphs for run in paragraph.runs))
            self.assertTrue(all(run.font.size is None for paragraph in reloaded.cell(1, 0).paragraphs for run in paragraph.runs))

            label_path = Path(directory) / "label.docx"
            document = Document()
            table = document.add_table(rows=1, cols=1)
            table.cell(0, 0).text = label
            document.save(str(label_path))
            metrics = docx_engine.finalize_docx_layout(label_path)
            self.assertEqual(metrics["compact_long_token_cells"], 0)
            reloaded = Document(str(label_path)).tables[0]
            self.assertTrue(all(run.font.size is None for paragraph in reloaded.cell(0, 0).paragraphs for run in paragraph.runs))

    def test_merged_cell_need_is_spread_over_its_span_not_duplicated(self) -> None:
        document = Document()
        table = document.add_table(rows=2, cols=3)
        merged = table.cell(0, 0).merge(table.cell(0, 1))
        merged.text = "merged_identifier_over_twenty_characters"
        table.cell(0, 2).text = "值"
        table.cell(1, 0).text = "alpha"
        table.cell(1, 1).text = "beta"
        table.cell(1, 2).text = "15.8519"
        widths = docx_engine._readable_column_widths(table, 8845)
        self.assertEqual(sum(widths), 8845)
        required = len("merged_identifier_over_twenty_characters") * 100 + 180
        self.assertGreaterEqual(widths[0] + widths[1], required)


class SignedNativeRenderTests(unittest.TestCase):
    def test_signed_numbers_pass_stock_native_layout_and_keep_symbols(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", title="带符号数值排版", mode="full-survey")
            source = Path(directory) / "signed.md"
            source.write_text(SIGNED_MARKDOWN, encoding="utf-8", newline="\n")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("MRP_PANDOC", None)
                rendered = commands.render_command(project, kind="research-design", input_value=str(source))
            deliverable = rendered["deliverable"]
            checked = commands.layout_check_command(project, deliverable=deliverable["id"])
            report = checked["layout_report_document"]
            checks = {item["id"]: item for item in report["checks"]}
            self.assertTrue(checked["passed"], [item for item in report["checks"] if not item["ok"]])
            detail = checks["table_tokens_unbroken"]["detail"]
            self.assertIn("种带符号", detail)
            self.assertIn("次出现", detail)
            self.assertGreaterEqual(len(report["pages"]), 1)


if __name__ == "__main__":
    unittest.main()
