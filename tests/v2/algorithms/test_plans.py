"""Plan field audit tests (S2-05).

The v1 analysis plan accepted a "multiplicity" field that the executor never
read. v2 rejects it, accepts the renamed "multiplicity_disclosure" as a
disclosure-only field, and rejects unknown fields instead of ignoring them.
"""

from __future__ import annotations

import unittest

from mrp.algorithms.plans import (
    DISCLOSURE,
    PLAN_FIELD_AUDIT,
    REJECTED,
    audit_plan_fields,
    validate_analysis_plan,
    validate_forecast_plan,
    validate_multiplicity,
)
from mrp.domain.errors import ErrorCode, MrpError


def _analysis_plan() -> dict:
    return {
        "schema_version": "1.0",
        "status": "confirmed",
        "input": "inputs/data.csv",
        "methods": [
            {
                "id": "desc",
                "type": "descriptive",
                "variables": ["x"],
                "rationale": "描述分布。",
            }
        ],
        "inference_scope": "仅描述性结论。",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }


class PlanFieldAuditTests(unittest.TestCase):
    def test_multiplicity_field_is_rejected(self) -> None:
        plan = _analysis_plan()
        plan["multiplicity"] = "bonferroni"
        with self.assertRaisesRegex(MrpError, "multiplicity") as caught:
            validate_analysis_plan(plan)
        payload = caught.exception.to_dict()
        self.assertEqual(payload["code"], ErrorCode.SCHEMA_INVALID.value)
        self.assertEqual(payload["details"]["rejected_field"], "multiplicity")
        self.assertEqual(payload["details"]["replacement"], "multiplicity_disclosure")

    def test_multiplicity_disclosure_is_accepted_as_disclosure_only(self) -> None:
        plan = _analysis_plan()
        plan["multiplicity_disclosure"] = "探索性演练，全部结果一并报告，不做确证性声明。"
        audit = validate_analysis_plan(plan)
        self.assertEqual(
            audit["classification"]["multiplicity_disclosure"], DISCLOSURE
        )
        self.assertNotIn("multiplicity_disclosure", audit["execution_fields"])
        self.assertIn("multiplicity_disclosure", audit["disclosure_fields"])

    def test_empty_multiplicity_disclosure_is_rejected(self) -> None:
        plan = _analysis_plan()
        plan["multiplicity_disclosure"] = "   "
        with self.assertRaisesRegex(MrpError, "multiplicity_disclosure"):
            validate_multiplicity(plan)

    def test_unknown_plan_field_is_rejected_not_ignored(self) -> None:
        plan = _analysis_plan()
        plan["unheard_field"] = "whatever"
        with self.assertRaisesRegex(MrpError, "unheard_field"):
            audit_plan_fields("analysis", plan)

    def test_unknown_method_field_is_rejected(self) -> None:
        plan = _analysis_plan()
        plan["methods"][0]["mystery_option"] = 1
        with self.assertRaisesRegex(MrpError, "mystery_option"):
            validate_analysis_plan(plan)

    def test_audit_classifies_execution_and_disclosure_fields(self) -> None:
        audit = validate_analysis_plan(_analysis_plan())
        self.assertIn("methods", audit["execution_fields"])
        self.assertIn("inference_scope", audit["disclosure_fields"])
        self.assertNotIn("inference_scope", audit["execution_fields"])

    def test_every_plan_type_has_a_rejected_classification_for_legacy_multiplicity(self) -> None:
        self.assertEqual(
            PLAN_FIELD_AUDIT["analysis"]["multiplicity"].classification, REJECTED
        )
        self.assertEqual(
            PLAN_FIELD_AUDIT["analysis"]["multiplicity_disclosure"].classification,
            DISCLOSURE,
        )

    def test_forecast_plan_audit_rejects_unknown_fields(self) -> None:
        plan = {
            "schema_version": "1.0",
            "status": "confirmed",
            "input": "inputs/sales.csv",
            "time_column": "month",
            "target": "sales",
            "frequency": "MS",
            "horizon": 6,
            "seasonal_period": 12,
            "exogenous": [],
            "future_exogenous": None,
            "methods": [{"id": "naive", "type": "naive"}],
            "backtest": {"initial": 36, "horizon": 3, "step": 6},
            "intervals": [0.8, 0.95],
            "primary_metric": "mase",
            "selection_policy": "best_by_metric",
            "missing_period_policy": "error",
            "confirmed_at": "2026-12-19T00:00:00Z",
        }
        audit = validate_forecast_plan(plan)
        self.assertIn("intervals", audit["execution_fields"])
        plan["surprise"] = True
        with self.assertRaisesRegex(MrpError, "surprise"):
            validate_forecast_plan(plan)

    def test_unknown_plan_type_is_rejected(self) -> None:
        with self.assertRaisesRegex(MrpError, "未知的计划类型"):
            audit_plan_fields("not_a_plan", {})


if __name__ == "__main__":
    unittest.main()
