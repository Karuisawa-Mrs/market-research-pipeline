"""Schema/field-audit agreement for the renamed multiplicity field (S2-05)."""

from __future__ import annotations

import unittest

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine.plans import validate_plan_document


def _plan() -> dict:
    return {
        "schema_version": "2.0",
        "plan_version": 1,
        "status": "confirmed",
        "input": "inputs/IN-001/dataset.csv",
        "methods": [
            {
                "id": "describe",
                "type": "descriptive",
                "rationale": "描述样本。",
                "variables": ["x"],
            }
        ],
        "inference_scope": "只作描述性推断。",
        "multiplicity_disclosure": "未做多重比较校正；本说明仅作披露，不改变 p 值。",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }


class AnalysisPlanDisclosureSchemaTests(unittest.TestCase):
    def test_plan_submit_accepts_multiplicity_disclosure(self) -> None:
        audit = validate_plan_document("analysis", _plan())
        self.assertEqual(audit["multiplicity_disclosure"], _plan()["multiplicity_disclosure"])
        self.assertIn("multiplicity_disclosure", audit["disclosure_fields"])

    def test_legacy_multiplicity_is_still_rejected_by_the_field_audit(self) -> None:
        plan = _plan()
        del plan["multiplicity_disclosure"]
        plan["multiplicity"] = "bonferroni"
        with self.assertRaises(MrpError) as raised:
            validate_plan_document("analysis", plan)
        self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)
        self.assertEqual(raised.exception.details["rejected_field"], "multiplicity")

    def test_empty_disclosure_is_rejected_at_the_schema_boundary(self) -> None:
        plan = _plan()
        plan["multiplicity_disclosure"] = ""
        with self.assertRaises(MrpError) as raised:
            validate_plan_document("analysis", plan)
        self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)


if __name__ == "__main__":
    unittest.main()
