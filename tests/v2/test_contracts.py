from __future__ import annotations

import json
import math
import unittest

from mrp.algorithms.contracts import (
    RESULT_FIELDS,
    ContractError,
    make_estimate,
    make_figure,
    make_result,
    make_sample,
    make_table,
    validate_figure,
    validate_result,
)


def _sample_bundle() -> dict:
    sample = make_sample(120, weighted=False)
    estimate = make_estimate("x1", 0.42, se=0.11, ci=[0.2, 0.64], p=0.001)
    table = make_table(
        "coef_table",
        ["变量", "系数"],
        [["x1", 0.42]],
        source="AR-001",
        title="回归系数表",
        denominator=120,
    )
    figure = make_figure(
        "hist_x1",
        "hist",
        "x1 分布",
        x_label="x1 取值",
        x_unit="分",
        y_label="频数",
        y_unit="家",
        caption="图 1 x1 分布",
        denominator=120,
    )
    return {"sample": sample, "estimate": estimate, "table": table, "figure": figure}


class ResultContractTests(unittest.TestCase):
    def test_success_result_matches_public_contract_shape(self) -> None:
        parts = _sample_bundle()
        result = make_result(
            "M-01",
            "linear_regression",
            sample=parts["sample"],
            estimates=[parts["estimate"]],
            diagnostics={"vif": {"x1": 1.7}, "r2": 0.31},
            tables=[parts["table"]],
            figures=[parts["figure"]],
        )
        self.assertEqual(tuple(result), RESULT_FIELDS)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["sample"], {"n": 120, "denominator": 120, "weighted": False})
        self.assertEqual(
            result["estimates"][0],
            {"name": "x1", "value": 0.42, "se": 0.11, "ci": [0.2, 0.64], "p": 0.001},
        )
        self.assertEqual(list(result["tables"][0]), ["id", "columns", "rows", "source", "title", "denominator"])
        self.assertEqual(
            result["figures"][0],
            {
                "id": "hist_x1",
                "type": "hist",
                "title": "x1 分布",
                "x": {"label": "x1 取值", "unit": "分"},
                "y": {"label": "频数", "unit": "家"},
                "caption": "图 1 x1 分布",
                "denominator": 120,
            },
        )
        self.assertEqual(result["warnings"], [])
        self.assertIsNone(result["error"])
        round_tripped = json.loads(json.dumps(result, ensure_ascii=False))
        self.assertEqual(validate_result(round_tripped), result)

    def test_defaults_produce_empty_but_valid_result(self) -> None:
        result = make_result("M-01", "descriptive")
        self.assertEqual(result["sample"], {"n": 0, "denominator": 0, "weighted": False})
        self.assertEqual(result["estimates"], [])
        self.assertEqual(result["diagnostics"], {})
        self.assertEqual(result["tables"], [])
        self.assertEqual(result["figures"], [])
        self.assertEqual(result["warnings"], [])
        self.assertIsNone(result["error"])

    def test_compatible_ok_alias_normalizes_to_succeeded(self) -> None:
        result = make_result("M-02", "t_test", status="ok")
        self.assertEqual(result["status"], "succeeded")
        payload = result.copy()
        payload["status"] = "ok"
        self.assertEqual(validate_result(payload)["status"], "succeeded")

    def test_validate_result_rejects_missing_unexpected_fields_and_bad_status(self) -> None:
        result = make_result("M-01", "descriptive")
        missing = dict(result)
        del missing["sample"]
        with self.assertRaises(ContractError):
            validate_result(missing)
        extra = dict(result)
        extra["unexpected"] = True
        with self.assertRaises(ContractError):
            validate_result(extra)
        bad_status = dict(result)
        bad_status["status"] = "done"
        with self.assertRaises(ContractError):
            validate_result(bad_status)

    def test_failed_and_partial_results_require_failure_reason(self) -> None:
        with self.assertRaises(ContractError):
            make_result("M-01", "linear_regression", status="failed")
        failed = make_result(
            "M-01",
            "linear_regression",
            status="failed",
            error={"code": "ALL_METHODS_FAILED", "message": "样本不足"},
        )
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"]["code"], "ALL_METHODS_FAILED")
        with self.assertRaises(ContractError):
            make_result("M-01", "linear_regression", status="partial")
        partial = make_result(
            "M-01",
            "linear_regression",
            status="partial",
            warnings=["一个子模型拟合失败"],
        )
        self.assertEqual(partial["status"], "partial")
        with self.assertRaises(ContractError):
            make_result("M-01", "linear_regression", status="succeeded", error="boom")

    def test_table_descriptor_requires_source_columns_and_row_width(self) -> None:
        with self.assertRaises(ContractError):
            make_table("t1", ["a", "b"], [[1, 2]], source="")
        with self.assertRaises(ContractError):
            make_table("t1", [], [], source="AR-001")
        with self.assertRaises(ContractError):
            make_table("t1", ["a", "b"], [[1]], source="AR-001")
        with self.assertRaises(ContractError):
            make_table("t1", ["a"], [[{"x": 1}]], source="AR-001")

    def test_figure_descriptor_requires_reader_labels_units_and_denominator(self) -> None:
        valid = {
            "id": "f1",
            "type": "line",
            "title": "预测趋势",
            "x": {"label": "月份", "unit": "月"},
            "y": {"label": "销量", "unit": "万元"},
            "caption": "图 2 预测趋势",
            "denominator": 24,
        }
        self.assertEqual(validate_figure(valid), valid)
        for field in ("title", "caption", "denominator"):
            broken = dict(valid)
            broken[field] = "" if field != "denominator" else -1
            with self.assertRaises(ContractError):
                validate_figure(broken)
        broken_axis = dict(valid)
        broken_axis["x"] = {"label": "月份", "unit": ""}
        with self.assertRaises(ContractError):
            validate_figure(broken_axis)
        broken_extra = dict(valid)
        broken_extra["source"] = "AR-001"
        self.assertEqual(validate_figure(broken_extra)["source"], "AR-001")

    def test_estimate_and_sample_validation_rejects_non_finite_and_negative(self) -> None:
        with self.assertRaises(ContractError):
            make_estimate("x", math.nan)
        with self.assertRaises(ContractError):
            make_estimate("x", 1.0, se=math.inf)
        with self.assertRaises(ContractError):
            make_estimate("x", 1.0, p=1.2)
        with self.assertRaises(ContractError):
            make_estimate("x", 1.0, ci=[1.0, 0.5])
        with self.assertRaises(ContractError):
            make_sample(-1)
        self.assertEqual(make_sample(10), {"n": 10, "denominator": 10, "weighted": False})
        self.assertEqual(
            make_sample(10, 25, weighted=True),
            {"n": 10, "denominator": 25, "weighted": True},
        )


if __name__ == "__main__":
    unittest.main()
