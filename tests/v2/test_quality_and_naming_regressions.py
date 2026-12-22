"""Regressions for boolean quality columns and ambiguous PII variable names."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from mrp.algorithms.privacy import classify_sensitivity, is_hard_identifier_name
from mrp.algorithms.questionnaire import validate_questionnaire_spec
from mrp.algorithms.simulate import simulate_responses
from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.commands.data import _data_profile
from mrp.engine.state import load_state
from tests.v2.engine_helpers import make_project
from tests.v2.provenance import fixtures


class BooleanQualityProfileTests(unittest.TestCase):
    def test_derive_boolean_indicators_and_profile_without_mutating_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", title="布尔派生画像测试")
            ids = fixtures.submit_plans(project, with_quality=False)
            commands.simulate_command(project, plan_id=ids["simulation"])
            document = fixtures.quality_plan(
                "inputs/IN-001/simulated-responses.csv", "inputs/IN-002/flagged.csv"
            )
            document["operations"] = [
                {"type": "derive", "new_column": "is_small", "expression": "enterprise_size == 'small'"},
                {"type": "derive", "new_column": "is_high_usage", "expression": "usage_score >= 4"},
            ]
            draft = project / "drafts" / "quality-bool.json"
            draft.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
            submitted = commands.plan_submit_command(project, plan_type="quality", plan_file=draft)
            commands.plan_confirm_command(
                project,
                plan_id=submitted["plan"]["id"],
                decision_id=fixtures.confirm_data_gate(project),
            )
            result = commands.quality_command(project, plan_id=submitted["plan"]["id"])
            frame = pd.read_csv(project / result["output_path"])
            self.assertTrue(pd.api.types.is_bool_dtype(frame["is_small"].dtype))
            self.assertTrue(pd.api.types.is_bool_dtype(frame["is_high_usage"].dtype))
            self.assertTrue(frame["is_small"].isin([True, False]).all())
            self.assertEqual(result["derived_dataset"]["id"], "IN-002")
            state = load_state(project)
            profile_entry = next(
                item
                for item in reversed(state["artifacts"])
                if item["kind"] == "data_profile"
            )
            profile = json.loads((project / profile_entry["path"]).read_text(encoding="utf-8"))
            columns = {item["name"]: item for item in profile["columns"]}
            self.assertEqual(columns["is_small"]["dtype"], "bool")
            self.assertAlmostEqual(columns["is_small"]["numeric_summary"]["mean"], float(frame["is_small"].mean()))
            self.assertEqual(columns["is_small"]["numeric_summary"]["min"], 0.0)
            self.assertEqual(columns["is_small"]["numeric_summary"]["max"], 1.0)
            self.assertEqual(columns["is_high_usage"]["missing_count"], 0)
            self.assertIsNotNone(columns["is_high_usage"]["numeric_summary"])

    def test_nullable_and_boolean_series_have_numeric_summaries(self) -> None:
        frame = pd.DataFrame(
            {
                "numpy_bool": [True, False, True, True],
                "nullable_bool": pd.Series([True, None, False, True], dtype="boolean"),
                "constant_bool": [False, False, False, False],
            }
        )
        profile = _data_profile(frame, "memory.csv")
        columns = {item["name"]: item for item in profile["columns"]}
        self.assertEqual(columns["numpy_bool"]["numeric_summary"]["mean"], 0.75)
        self.assertEqual(columns["nullable_bool"]["numeric_summary"]["mean"], 2 / 3)
        self.assertEqual(columns["nullable_bool"]["missing_count"], 1)
        self.assertEqual(columns["constant_bool"]["numeric_summary"]["max"], 0.0)
        # Profiling must not rewrite the caller's frame.
        self.assertEqual(str(frame["numpy_bool"].dtype), "bool")
        self.assertEqual(str(frame["nullable_bool"].dtype), "boolean")


class SensitiveVariableNameTests(unittest.TestCase):
    def test_classification_matrix_explicit_flag_and_conservative_default(self) -> None:
        protected_by_default = (
            "contact_email", "emergency_contact", "backup_contact", "primary_contact",
            "enterprise_contact", "contact_wechat", "contact_qq", "contact_tel",
            "contact_way", "contact_method", "contact_no", "contact_numbers",
            "contact_information", "telephone_number", "wechat_id", "qq_number",
            "passport_number", "bank_account", "wx_id", "customer_name", "home_address",
            "contact_person", "emergency_contact", "id_card_no", "bank_account_no",
            "ssn", "national_id", "national_id_no", "debit_card", "debit_card_number",
            "debit_card_no", "cellphone", "cellphone_number", "username", "home_addr",
            "street_addr", "mailing_addr",
            # Ambiguous constructs stay conservative when the flag is omitted;
            # authors explicitly declare them non-sensitive instead.
            "adopt_food_contact", "brand_identity", "brand_name_recall",
            "mobile_usage_frequency", "email_marketing_exposure",
        )
        for name in protected_by_default:
            verdict = classify_sensitivity(name, None)
            self.assertTrue(verdict["excluded"], name)
            self.assertEqual(verdict["classification"], "inferred_sensitive", name)
        hard_names = (
            "customer_email", "contact_email", "mobile_number", "telephone_number", "wechat_id",
            "qq_number", "passport_number", "bank_account", "contact_information",
            # Person/contact names and postal addresses are hard identifiers.
            "name", "customer_name", "full_name", "real_name", "first_name", "last_name",
            "contact_name", "contact_person", "emergency_contact", "backup_contact",
            "primary_contact", "enterprise_contact", "username", "account_name",
            "home_address", "contact_address", "customer_address", "mailing_address", "address",
            # Account, document and channel identifier variants, including wx/openid.
            "id_card_no", "bank_account_no", "credit_card_no", "social_security_no",
            "passport_no", "mobile_no", "phone_no", "wechat_openid", "wx_id", "wxid",
            "customer_wechat_id", "emergency_contact_phone",
            # Same-family gaps found in the third independent pass.
            "ssn", "national_id", "national_id_no", "debit_card", "debit_card_number",
            "debit_card_no", "cellphone", "cellphone_number", "username", "home_addr",
            "street_addr", "mailing_addr", "identity_number", "address_line1", "address_line2",
            "contact_numbers", "contact",
        )
        for name in hard_names:
            self.assertTrue(is_hard_identifier_name(name), name)
            conflict = classify_sensitivity(name, False)
            self.assertTrue(conflict["conflict"], name)
            self.assertTrue(conflict["excluded"], name)
            # Omitting the flag is never weaker than the hard identifier set.
            omitted = classify_sensitivity(name, None)
            self.assertTrue(omitted["excluded"], name)
            self.assertEqual(omitted["classification"], "inferred_sensitive", name)
        for name in ("adopt_food_contact", "brand_identity", "brand_name_recall", "mobile_usage_frequency", "email_marketing_exposure"):
            self.assertFalse(is_hard_identifier_name(name), name)
            verdict = classify_sensitivity(name, False)
            self.assertFalse(verdict["excluded"], name)
            self.assertIsNone(verdict["conflict"], name)
            self.assertEqual(verdict["classification"], "explicit_non_sensitive", name)
        explicit = classify_sensitivity("favorite_color", True)
        self.assertTrue(explicit["excluded"])
        self.assertEqual(explicit["classification"], "explicit_sensitive")

    def test_adopt_food_contact_explicitly_non_sensitive_can_be_key_distribution_and_scored(self) -> None:
        questionnaire = copy.deepcopy(fixtures.questionnaire_plan())
        items = questionnaire["sections"][0]["items"]
        items[1]["variable"] = "adopt_food_contact"
        items[1]["sensitive"] = False
        items[1]["text"] = "直接接触食品的内包装是否采用可降解材料？"
        items[1].pop("scale")
        items[1]["options"] = [{"value": 0, "label": "否"}, {"value": 1, "label": "是"}]
        questionnaire["scoring"][0]["source_variables"] = ["adopt_food_contact", "value_score"]
        plan = copy.deepcopy(fixtures.simulation_plan())
        plan["key_distributions"] = [
            {"variable": "adopt_food_contact", "probabilities": [{"value": 0, "proportion": 0.4}, {"value": 1, "proportion": 0.6}]}
        ]
        validate_questionnaire_spec(questionnaire)
        result = simulate_responses(plan, questionnaire, fixtures.sampling_plan(), simulation_plan_sha256="a" * 64)
        frame = result["frame"]
        self.assertIn("adopt_food_contact", frame.columns)
        self.assertEqual(int(frame["adopt_food_contact"].isna().sum()), 0)
        self.assertEqual(set(frame["adopt_food_contact"].unique()), {0, 1})
        self.assertEqual(int(frame["usage_mean"].isna().sum()), 0)
        self.assertEqual(result["pii_excluded_variables"], [])
        self.assertEqual(result["privacy_classifications"], [])

    def test_omitted_contact_fields_are_inferred_excluded_and_disclosed(self) -> None:
        questionnaire = copy.deepcopy(fixtures.questionnaire_plan())
        items = questionnaire["sections"][0]["items"]
        items[2]["variable"] = "contact_email"
        items[2].pop("scale")
        items[2]["response_type"] = "text"
        questionnaire["scoring"] = []
        items.append({"id": "Q4", "variable": "adopt_food_contact", "sensitive": False, "text": "接触食品的内包装是否可降解？", "response_type": "single_choice", "required": True, "options": [{"value": 0, "label": "否"}, {"value": 1, "label": "是"}]})
        items.append({"id": "Q5", "variable": "emergency_contact", "sensitive": True, "text": "紧急联系人", "response_type": "text", "required": False})
        validate_questionnaire_spec(questionnaire)
        result = simulate_responses(copy.deepcopy(fixtures.simulation_plan()), questionnaire, fixtures.sampling_plan(), simulation_plan_sha256="b" * 64)
        self.assertTrue(result["frame"]["adopt_food_contact"].notna().any())
        self.assertTrue(result["frame"]["contact_email"].isna().all())
        self.assertTrue(result["frame"]["emergency_contact"].isna().all())
        self.assertEqual(result["pii_excluded_variables"], ["contact_email", "emergency_contact"])
        audit = {item["variable"]: item for item in result["privacy_classifications"]}
        self.assertEqual(audit["contact_email"]["classification"], "inferred_sensitive")
        self.assertEqual(audit["emergency_contact"]["classification"], "explicit_sensitive")
        self.assertEqual(audit["emergency_contact"]["final_non_null_count"], 0)
        self.assertNotIn("adopt_food_contact", audit)

    def test_inferred_excluded_default_generation_is_missing(self) -> None:
        questionnaire = copy.deepcopy(fixtures.questionnaire_plan())
        questionnaire["sections"][0]["items"].append({"id": "Q4", "variable": "emergency_contact", "text": "紧急联系人", "response_type": "likert", "required": True, "scale": {"minimum": 1, "maximum": 5}})
        validate_questionnaire_spec(questionnaire)
        result = simulate_responses(copy.deepcopy(fixtures.simulation_plan()), questionnaire, fixtures.sampling_plan(), simulation_plan_sha256="c" * 64)
        self.assertTrue(result["frame"]["emergency_contact"].isna().all())
        self.assertEqual(result["pii_excluded_variables"], ["emergency_contact"])

    def test_construct_profile_cannot_override_excluded_sensitive_variable(self) -> None:
        questionnaire = copy.deepcopy(fixtures.questionnaire_plan())
        questionnaire["sections"][0]["items"].append({"id": "Q4", "variable": "emergency_contact", "sensitive": True, "text": "紧急联系人", "response_type": "likert", "required": True, "scale": {"minimum": 1, "maximum": 5}})
        plan = copy.deepcopy(fixtures.simulation_plan())
        plan["construct_profiles"] = [{"name": "leaky_construct", "variables": ["emergency_contact", "value_score"], "correlation": 0.5}]
        validate_questionnaire_spec(questionnaire)
        with self.assertRaises(MrpError) as raised:
            simulate_responses(plan, questionnaire, fixtures.sampling_plan(), simulation_plan_sha256="d" * 64)
        self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
        self.assertIn("emergency_contact", raised.exception.reason)
        self.assertEqual(raised.exception.object, "simulation construct_profiles")

    def test_key_distribution_cannot_request_excluded_sensitive_variable(self) -> None:
        questionnaire = copy.deepcopy(fixtures.questionnaire_plan())
        items = questionnaire["sections"][0]["items"]
        items[1]["variable"] = "contact_wechat"
        items[1].pop("scale")
        items[1]["options"] = [{"value": 0, "label": "否"}, {"value": 1, "label": "是"}]
        questionnaire["scoring"] = []
        plan = copy.deepcopy(fixtures.simulation_plan())
        plan["key_distributions"] = [{"variable": "contact_wechat", "probabilities": [{"value": 0, "proportion": 0.5}, {"value": 1, "proportion": 0.5}]}]
        with self.assertRaises(MrpError) as raised:
            simulate_responses(plan, questionnaire, fixtures.sampling_plan(), simulation_plan_sha256="e" * 64)
        self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
        self.assertIn("contact_wechat", raised.exception.reason)
        self.assertEqual(raised.exception.object, "simulation key_distributions")

    def test_hard_identifier_cannot_be_declared_non_sensitive(self) -> None:
        questionnaire = copy.deepcopy(fixtures.questionnaire_plan())
        questionnaire["sections"][0]["items"][1]["variable"] = "customer_email"
        questionnaire["sections"][0]["items"][1]["sensitive"] = False
        questionnaire["scoring"] = []
        with self.assertRaises(MrpError) as raised:
            validate_questionnaire_spec(questionnaire)
        self.assertIn("customer_email", raised.exception.object)
        self.assertIn("sensitive=false", raised.exception.reason)


if __name__ == "__main__":
    unittest.main()
