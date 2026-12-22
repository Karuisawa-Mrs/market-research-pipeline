from __future__ import annotations

import unittest

from mrp.domain.errors import ErrorCode, MrpError, exit_code_for
from mrp.domain.exit_codes import ExitCode
from mrp.domain.outcomes import (
    SUCCESS_STATUSES,
    ExecutionStatus,
    classify_statuses,
    normalize_status,
)


class ErrorObjectTests(unittest.TestCase):
    def test_error_dict_has_fixed_required_and_optional_fields(self) -> None:
        error = MrpError(
            ErrorCode.INVALID_JSON,
            object="plans/analysis-plan.json",
            reason="JSON 语法错误",
            fix=["修正 JSON 语法后重试"],
            next_command="mrp plan submit --file plans/analysis-plan.json",
            details={"line": 1, "column": 12},
        )
        payload = error.to_dict()
        self.assertEqual(payload["code"], "INVALID_JSON")
        self.assertEqual(payload["object"], "plans/analysis-plan.json")
        self.assertEqual(payload["reason"], "JSON 语法错误")
        self.assertEqual(payload["fix"], ["修正 JSON 语法后重试"])
        self.assertEqual(payload["next_command"], "mrp plan submit --file plans/analysis-plan.json")
        self.assertEqual(payload["details"], {"line": 1, "column": 12})
        self.assertEqual(error.exit_code, ExitCode.INPUT_ERROR)

    def test_error_dict_omits_unset_optional_fields_and_accepts_string_fix(self) -> None:
        error = MrpError(
            "CUSTOM_CODE",
            object="thing",
            reason="原因",
            fix="单条修复动作",
        )
        payload = error.to_dict()
        self.assertEqual(payload["code"], "CUSTOM_CODE")
        self.assertEqual(payload["fix"], ["单条修复动作"])
        self.assertNotIn("next_command", payload)
        self.assertNotIn("details", payload)
        self.assertEqual(error.exit_code, ExitCode.INTERNAL_ERROR)

    def test_error_requires_non_empty_identity_fields(self) -> None:
        with self.assertRaises(ValueError):
            MrpError(ErrorCode.INVALID_ARGUMENT, object="", reason="x")
        with self.assertRaises(ValueError):
            MrpError(ErrorCode.INVALID_ARGUMENT, object="x", reason="")
        with self.assertRaises(ValueError):
            MrpError("", object="x", reason="x")

    def test_exit_code_mapping_matches_design_table(self) -> None:
        self.assertEqual(exit_code_for(ErrorCode.INVALID_ARGUMENT), ExitCode.INPUT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.FILE_NOT_FOUND), ExitCode.INPUT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.SCHEMA_INVALID), ExitCode.INPUT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.PATH_FORBIDDEN), ExitCode.INPUT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.PLAN_NOT_CONFIRMED), ExitCode.STATE_CONFLICT)
        self.assertEqual(exit_code_for(ErrorCode.HASH_MISMATCH), ExitCode.STATE_CONFLICT)
        self.assertEqual(
            exit_code_for(ErrorCode.PROVENANCE_TRACK_CONFLICT), ExitCode.STATE_CONFLICT
        )
        self.assertEqual(exit_code_for(ErrorCode.ALL_METHODS_FAILED), ExitCode.EXECUTION_FAILED)
        self.assertEqual(
            exit_code_for(ErrorCode.FORECAST_FINAL_FIT_FAILED), ExitCode.EXECUTION_FAILED
        )
        self.assertEqual(exit_code_for(ErrorCode.LAYOUT_CHECK_FAILED), ExitCode.ACCEPTANCE_FAILED)
        self.assertEqual(exit_code_for(ErrorCode.DEPENDENCY_MISSING), ExitCode.ENVIRONMENT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.PERMISSION_DENIED), ExitCode.ENVIRONMENT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.RESOURCE_MISSING), ExitCode.ENVIRONMENT_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.INTERNAL_ERROR), ExitCode.INTERNAL_ERROR)
        self.assertEqual(exit_code_for(ErrorCode.INTERRUPTED), ExitCode.INTERRUPTED)
        self.assertEqual(exit_code_for("UNKNOWN_CODE"), ExitCode.INTERNAL_ERROR)

    def test_explicit_exit_code_override_is_honored(self) -> None:
        error = MrpError(
            ErrorCode.REPORT_PLACEHOLDER,
            object="report_model.placeholder",
            reason="占位文本未替换",
            exit_code=ExitCode.ACCEPTANCE_FAILED,
        )
        self.assertEqual(error.exit_code, ExitCode.ACCEPTANCE_FAILED)
        self.assertEqual(str(error), "[REPORT_PLACEHOLDER] 占位文本未替换 (report_model.placeholder)")


class OutcomeVocabularyTests(unittest.TestCase):
    def test_classify_statuses_preserves_fix_batch1_semantics(self) -> None:
        self.assertEqual(SUCCESS_STATUSES, frozenset({"ok", "succeeded"}))
        self.assertEqual(classify_statuses([]), "failed")
        self.assertEqual(classify_statuses(["ok"]), "succeeded")
        self.assertEqual(classify_statuses(["ok", "succeeded"]), "succeeded")
        self.assertEqual(classify_statuses(["succeeded", "partial"]), "partial")
        self.assertEqual(classify_statuses(["ok", "failed"]), "partial")
        self.assertEqual(classify_statuses(["failed", "failed"]), "failed")
        self.assertEqual(classify_statuses(["weird"]), "failed")

    def test_normalize_status_accepts_ok_alias_and_canonical_values(self) -> None:
        self.assertEqual(normalize_status("ok"), "succeeded")
        self.assertEqual(normalize_status("succeeded"), "succeeded")
        self.assertEqual(normalize_status(ExecutionStatus.PARTIAL), "partial")
        self.assertEqual(normalize_status("failed"), "failed")
        self.assertEqual(ExecutionStatus.SUCCEEDED.value, "succeeded")
        self.assertEqual(ExecutionStatus.PARTIAL.value, "partial")
        self.assertEqual(ExecutionStatus.FAILED.value, "failed")
        with self.assertRaises(ValueError):
            normalize_status("unknown")


if __name__ == "__main__":
    unittest.main()
