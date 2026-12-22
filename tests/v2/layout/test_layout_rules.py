"""Pure rule tests for §7.5 page-level layout evaluation (no LibreOffice)."""

from __future__ import annotations

import copy
import unittest
from types import SimpleNamespace

from mrp.engine.render.docx import SIMULATION_MARKER
from mrp.engine.render.layout import _page_record, evaluate_layout


def _info() -> dict:
    return {
        "tables": [
            {
                "style_id": "Table",
                "style_exists": True,
                "borders_visible": True,
                "grid_twips": [4000, 4000],
                "widths_consistent": True,
                "rows": 2,
                "columns": 2,
                "first_cell": "指标",
            }
        ],
        "table_count": 1,
        "expected_table_cells": 4,
        "headings": [{"level": 1, "text": "方法"}],
        "toc_field": False,
        "math_count": 0,
        "rehearsal_marked": False,
    }


def _record(number: int = 1, *, text: str = "标题\n方法\n正文", blank: bool = False, fonts=None) -> dict:
    return {
        "public": {
            "number": number,
            "width": 595.3,
            "height": 841.89,
            "blank": blank,
            "table_cells": 4,
            "text_blocks": 3,
        },
        "sorted_text": text,
        "body_blocks": [(0, 10, 0, 30, "标题"), (0, 40, 0, 60, "方法"), (0, 70, 0, 90, "正文")],
        "fonts": list(fonts or []),
        "horizontal": [(1.0, 1.0, 1.0)] * 3,
        "vertical": [(1.0, 1.0, 1.0)] * 3,
    }


def _by_id(checks: list[dict]) -> dict[str, dict]:
    return {item["id"]: item for item in checks}


class LayoutRuleTests(unittest.TestCase):
    def test_baseline_passes_every_check(self) -> None:
        checks = _by_id(evaluate_layout(_info(), [_record()]))
        self.assertEqual(len(checks), 14)
        self.assertTrue(all(item["ok"] for item in checks.values()), [item for item in checks.values() if not item["ok"]])
        self.assertTrue(checks["table_tokens_unbroken"]["ok"])

    def _token_info(self, counts: dict[str, int]) -> dict:
        info = _info()
        info["tables"][0]["token_counts"] = counts
        info["tables"][0]["tokens"] = sorted(counts)
        return info

    def test_table_tokens_split_or_sign_loss_in_pdf_are_rejected(self) -> None:
        counts = {"hw_multiplicative": 1, "1961-01-01": 1, "+4.1840": 1, "-0.0031": 1, "+6.7890%": 1, "63.7705": 1}
        info = self._token_info(counts)
        intact = _record(text="标题\nhw_multiplicative\n1961-01-01\n+4.1840\n-0.0031\n+6.7890%\n63.7705")
        checks = _by_id(evaluate_layout(info, [intact]))
        self.assertTrue(checks["table_tokens_unbroken"]["ok"], checks["table_tokens_unbroken"])
        self.assertIn("6 种", checks["table_tokens_unbroken"]["detail"])
        self.assertIn("6 次出现", checks["table_tokens_unbroken"]["detail"])
        broken_cases = {
            "date split": ("1961-01-\n01", "1961-01-01"),
            "explicit plus lost": ("4.1840", "+4.1840"),
            "minus separated": ("- 0.0031", "-0.0031"),
            "identifier split": ("hw_multiplic\native", "hw_multiplicative"),
            "percent sign lost": ("+6.7890", "+6.7890%"),
        }
        for label, (replacement, expected_missing) in broken_cases.items():
            with self.subTest(label=label):
                text = intact["sorted_text"]
                replacement_token = {"1961-01-01": "1961-01-01", "+4.1840": "+4.1840", "-0.0031": "-0.0031", "hw_multiplicative": "hw_multiplicative", "+6.7890%": "+6.7890%"}[expected_missing]
                broken = _record(text=text.replace(replacement_token, replacement))
                checks = _by_id(evaluate_layout(info, [broken]))
                self.assertFalse(checks["table_tokens_unbroken"]["ok"], label)
                self.assertIn(expected_missing, checks["table_tokens_unbroken"]["detail"])

    def test_token_occurrences_are_counted_not_deduplicated(self) -> None:
        info = self._token_info({"hw_multiplicative": 2, "+4.1840": 1})
        # One table cell broken but the same identifier repeated in prose can
        # still satisfy the document-wide multiplicity. This is the explicitly
        # documented residual boundary; repeated continuation headers making
        # the PDF count larger are legitimate and accepted.
        observed_once = _record(text="标题\nhw_multiplicative\n+4.1840")
        missing_count = _by_id(evaluate_layout(info, [observed_once]))
        self.assertFalse(missing_count["table_tokens_unbroken"]["ok"])
        self.assertIn("需2次，实见1次", missing_count["table_tokens_unbroken"]["detail"])
        repeated_in_pdf = _by_id(evaluate_layout(info, [_record(text="标题\nhw_multiplicative hw_multiplicative\n+4.1840")]))
        self.assertTrue(repeated_in_pdf["table_tokens_unbroken"]["ok"])

    def test_low_but_present_answer_is_not_mistaken_for_orphan_heading(self) -> None:
        class _FakePage:
            rect = SimpleNamespace(width=595.3, height=841.89)

            def get_text(self, kind: str, sort: bool = False):
                if kind == "blocks":
                    return [
                        (79.4, 726.7, 191.4, 746.9, "局限性与推断边界\n", 0, 0),
                        (79.4, 751.9, 226.3, 767.1, " 当前无登记的限制项。\n", 0, 0),
                        (297.2, 793.7, 303.9, 805.9, "2\n", 0, 0),
                    ]
                return "局限性与推断边界\n当前无登记的限制项。\n2\n"

            def get_images(self, full: bool = True):
                return []

            def get_drawings(self):
                return []

            def get_fonts(self):
                return []

        record = _page_record(_FakePage(), 2)
        self.assertEqual(record["body_blocks"][-1][4].strip(), "当前无登记的限制项。")
        info = _info()
        info["headings"] = [{"level": 2, "text": "局限性与推断边界"}]
        checks = _by_id(evaluate_layout(info, [record]))
        self.assertTrue(checks["no_orphan_headings"]["ok"], checks["no_orphan_headings"])

        class _OrphanPage(_FakePage):
            def get_text(self, kind: str, sort: bool = False):
                if kind == "blocks":
                    return [
                        (79.4, 726.7, 191.4, 746.9, "局限性与推断边界\n", 0, 0),
                        (297.2, 793.7, 303.9, 805.9, "2\n", 0, 0),
                    ]
                return "局限性与推断边界\n2\n"

        orphan = _page_record(_OrphanPage(), 2)
        checks = _by_id(evaluate_layout(info, [orphan]))
        self.assertFalse(checks["no_orphan_headings"]["ok"])
        self.assertIn("局限性与推断边界", checks["no_orphan_headings"]["detail"])

    def test_blank_page_is_rejected(self) -> None:
        records = [_record(1), _record(2, text="", blank=True)]
        checks = _by_id(evaluate_layout(_info(), records))
        self.assertFalse(checks["no_blank_pages"]["ok"])
        self.assertEqual(checks["no_blank_pages"]["page"], 2)
        self.assertIn("空白页", checks["no_blank_pages"]["detail"])
        self.assertTrue(checks["pages_rendered"]["ok"])

    def test_empty_toc_field_or_heading_without_entries_fails(self) -> None:
        info = _info()
        info["toc_field"] = True
        checks = _by_id(evaluate_layout(info, [_record()]))
        self.assertFalse(checks["no_empty_toc"]["ok"])
        self.assertIn("TOC 域", checks["no_empty_toc"]["detail"])

        records = [_record(text="标题\n目录\n\n1")]
        checks = _by_id(evaluate_layout(info, records))
        self.assertFalse(checks["no_empty_toc"]["ok"])
        self.assertIn("空白目录", checks["no_empty_toc"]["detail"])

        info["toc_field"] = False
        records = [_record(text="标题\n目录\n方法\n正文")]
        checks = _by_id(evaluate_layout(info, records))
        self.assertTrue(checks["no_empty_toc"]["ok"])
        self.assertIn("1 个", checks["no_empty_toc"]["detail"])

    def test_missing_borders_or_pdf_grid_lines_fails(self) -> None:
        info = _info()
        info["tables"][0]["borders_visible"] = False
        checks = _by_id(evaluate_layout(info, [_record()]))
        self.assertFalse(checks["table_borders_visible"]["ok"])
        self.assertIn("style=Table", checks["table_borders_visible"]["detail"])

        info = _info()
        record = _record()
        record["horizontal"] = []
        record["vertical"] = []
        record["public"]["table_cells"] = 0
        checks = _by_id(evaluate_layout(info, [record]))
        self.assertFalse(checks["table_borders_rendered"]["ok"])
        self.assertIn("检出单元格 0/4", checks["table_borders_rendered"]["detail"])

    def test_inconsistent_tbl_grid_and_cell_widths_fail(self) -> None:
        info = _info()
        info["tables"][0]["widths_consistent"] = False
        checks = _by_id(evaluate_layout(info, [_record()]))
        self.assertFalse(checks["table_grid_cell_widths"]["ok"])
        self.assertIn("表1", checks["table_grid_cell_widths"]["detail"])

    def test_matrix_first_column_must_reach_6_5cm_and_others_equal(self) -> None:
        info = _info()
        table = info["tables"][0]
        table.update({"first_cell": "项目", "grid_twips": [3000, 1500, 1500, 1500], "columns": 4})
        checks = _by_id(evaluate_layout(info, [_record()]))
        self.assertFalse(checks["matrix_column_width"]["ok"])
        self.assertIn("小于 6.5cm", checks["matrix_column_width"]["detail"])

        table.update({"grid_twips": [3969, 969, 969, 1400]})
        checks = _by_id(evaluate_layout(info, [_record()]))
        self.assertFalse(checks["matrix_column_width"]["ok"])
        self.assertIn("不均分", checks["matrix_column_width"]["detail"])

        table.update({"grid_twips": [3969, 1204, 1204, 1204, 1206], "columns": 5})
        checks = _by_id(evaluate_layout(info, [_record()]))
        self.assertTrue(checks["matrix_column_width"]["ok"])
        self.assertIn("7.0cm", checks["matrix_column_width"]["detail"])

    def test_heading_as_last_block_on_page_is_an_orphan(self) -> None:
        records = [_record(), _record(2, text="后续正文")]
        records[0]["body_blocks"] = [(0, 10, 0, 30, "标题"), (0, 700, 0, 720, "方法")]
        checks = _by_id(evaluate_layout(_info(), records))
        self.assertFalse(checks["no_orphan_headings"]["ok"])
        self.assertEqual(checks["no_orphan_headings"]["page"], 1)
        self.assertIn("孤行标题", checks["no_orphan_headings"]["detail"])

    def test_latex_residue_and_placeholders_fail(self) -> None:
        checks = _by_id(evaluate_layout(_info(), [_record(text="标题\n方法\n残留 \\frac{1}{2}")]))
        self.assertFalse(checks["no_latex_residue"]["ok"])
        self.assertIn("\\frac", checks["no_latex_residue"]["detail"])
        self.assertTrue(checks["no_placeholder_text"]["ok"])

        checks = _by_id(evaluate_layout(_info(), [_record(text="标题\n方法\n结论待补充。")]))
        self.assertFalse(checks["no_placeholder_text"]["ok"])
        self.assertIn("待补充", checks["no_placeholder_text"]["detail"])
        self.assertTrue(checks["no_latex_residue"]["ok"])

    def test_formula_requires_visible_math_trace_in_pdf(self) -> None:
        info = _info()
        info["math_count"] = 1
        checks = _by_id(evaluate_layout(info, [_record(text="标题\n方法\n正文")]))
        self.assertFalse(checks["formula_rendered"]["ok"])
        checks = _by_id(evaluate_layout(info, [_record(text="标题\n方法\n均值 β1", fonts=["ABCD+OpenSymbol"])]))
        self.assertTrue(checks["formula_rendered"]["ok"])
        self.assertIn("1 个原生 OMML", checks["formula_rendered"]["detail"])

    def test_reader_labels_units_and_captions_are_required_for_report_model(self) -> None:
        model = {
            "meta": {"data_origin": "real", "release_class": "evidence"},
            "figures": [
                {
                    "title": "自变量与响应值散点图",
                    "caption": "展示两个核心测量变量之间的正向线性关系。",
                    "x_label": "自变量得分",
                    "y_label": "响应值",
                    "x_unit": "分",
                    "y_unit": "分",
                }
            ],
            "tables": [{"title": "描述统计表"}],
        }
        checks = _by_id(evaluate_layout(_info(), [_record()], model))
        self.assertFalse(checks["reader_labels_and_units"]["ok"])
        self.assertIn("自变量与响应值散点图", checks["reader_labels_and_units"]["detail"])
        text = (
            "自变量与响应值散点图\n展示两个核心测量变量之间的正向线性关系。\n"
            "横轴：自变量得分（分）\n纵轴：响应值（分）\n描述统计表"
        )
        checks = _by_id(evaluate_layout(_info(), [_record(text=text)], model))
        self.assertTrue(checks["reader_labels_and_units"]["ok"])
        self.assertIn("6 项", checks["reader_labels_and_units"]["detail"])

    def test_rehearsal_model_requires_marker_on_every_page(self) -> None:
        model = {"meta": {"data_origin": "simulated", "release_class": "rehearsal"}, "figures": [], "tables": []}
        info = _info()
        records = [_record(text=SIMULATION_MARKER + "\n正文")]
        checks = _by_id(evaluate_layout(info, records, model))
        self.assertFalse(checks["rehearsal_marking"]["ok"])
        info["rehearsal_marked"] = True
        checks = _by_id(evaluate_layout(info, records, model))
        self.assertTrue(checks["rehearsal_marking"]["ok"])
        second = _record(2, text="第二页正文")
        checks = _by_id(evaluate_layout(info, [records[0], second], model))
        self.assertFalse(checks["rehearsal_marking"]["ok"])
        self.assertIn("1/2", checks["rehearsal_marking"]["detail"])

    def test_evaluation_does_not_mutate_inputs(self) -> None:
        info = _info()
        records = [_record()]
        original = copy.deepcopy((info, records))
        evaluate_layout(info, records)
        self.assertEqual((info, records), original)


if __name__ == "__main__":
    unittest.main()
