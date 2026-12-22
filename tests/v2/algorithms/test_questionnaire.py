"""Questionnaire validation and reverse-scoring tests (S1-07, S1-08).

Ported from fix-batch1 "tests/test_questionnaire_validation.py" and
"tests/test_reverse_scoring.py", adapted to the v2 algorithm library.

The v1 tests exercised the project-level renderer and simulation runner. v2
keeps the algorithm layer free of project I/O, so the ported cases assert the
shared semantic validator and the scoring core directly, and assert that the
failures are structured error objects with object, reason and fix.
"""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from mrp.algorithms.questionnaire import (
    apply_construct_scoring,
    option_values,
    reverse_score_series,
    scale_bounds,
    validate_questionnaire_spec,
)
from mrp.algorithms.simulate import simulate_responses
from mrp.domain.errors import ErrorCode, MrpError


def _base_spec() -> dict:
    return {
        "schema_version": "1.0",
        "status": "confirmed",
        "title": "测试问卷",
        "version": "1.0",
        "sections": [
            {
                "id": "s1",
                "title": "第一部分",
                "items": [
                    {
                        "id": "Q1",
                        "variable": "v1",
                        "text": "请选择",
                        "response_type": "single_choice",
                        "required": True,
                        "options": [
                            {"value": "a", "label": "甲"},
                            {"value": "b", "label": "乙"},
                        ],
                    }
                ],
            }
        ],
        "scoring": [],
        "confirmed_at": "2026-12-18T00:00:00Z",
    }


class QuestionnaireValidationTests(unittest.TestCase):
    def test_missing_variable_is_actionable(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"][0].pop("variable")
        with self.assertRaisesRegex(MrpError, "item Q1 needs a non-empty variable"):
            validate_questionnaire_spec(spec)

    def test_schema_valid_matrix_without_rows_is_actionable(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"][0] = {
            "id": "Q1",
            "text": "矩阵题",
            "response_type": "matrix",
            "required": True,
            "scale": {"minimum": 1, "maximum": 5},
        }
        with self.assertRaisesRegex(MrpError, "needs matrix_rows"):
            validate_questionnaire_spec(spec)

    def test_schema_valid_likert_without_options_or_scale_is_actionable(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"][0] = {
            "id": "Q1",
            "variable": "v1",
            "text": "量表题",
            "response_type": "likert",
            "required": True,
        }
        with self.assertRaisesRegex(MrpError, "needs options or a scale"):
            validate_questionnaire_spec(spec)

    def test_skip_to_without_target_item_id_is_actionable(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"][0]["routing"] = [
            {"operator": "equals", "value": "a", "action": "skip_to"}
        ]
        with self.assertRaisesRegex(MrpError, "target_item_id"):
            validate_questionnaire_spec(spec)

    def test_routing_target_must_exist_and_follow_source(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"].append(
            {
                "id": "Q2",
                "variable": "v2",
                "text": "第二题",
                "response_type": "text",
                "required": False,
            }
        )
        spec["sections"][0]["items"][0]["routing"] = [
            {
                "operator": "equals",
                "value": "a",
                "action": "skip_to",
                "target_item_id": "Q9",
            }
        ]
        with self.assertRaisesRegex(MrpError, "does not exist"):
            validate_questionnaire_spec(spec)
        spec["sections"][0]["items"][0]["routing"][0]["target_item_id"] = "Q2"
        validate_questionnaire_spec(spec)
        spec["sections"][0]["items"][1]["routing"] = [
            {
                "operator": "equals",
                "value": "x",
                "action": "skip_to",
                "target_item_id": "Q1",
            }
        ]
        with self.assertRaisesRegex(MrpError, "must follow"):
            validate_questionnaire_spec(spec)

    def test_routing_value_must_match_options(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"][0]["routing"] = [
            {"operator": "equals", "value": "zzz", "action": "end"}
        ]
        with self.assertRaisesRegex(MrpError, "not in its options"):
            validate_questionnaire_spec(spec)

    def test_validation_failure_is_a_structured_error_object(self) -> None:
        spec = _base_spec()
        spec["sections"][0]["items"][0].pop("variable")
        with self.assertRaises(MrpError) as caught:
            validate_questionnaire_spec(spec)
        payload = caught.exception.to_dict()
        self.assertEqual(payload["code"], ErrorCode.QUESTIONNAIRE_INVALID.value)
        self.assertEqual(payload["object"], "questionnaire item Q1")
        self.assertTrue(payload["reason"])
        self.assertTrue(payload["fix"])


class ReverseScoringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.variables = {
            "normal_item": {"reverse_scored": False, "scale": {"minimum": 1, "maximum": 5}},
            "reverse_item": {"reverse_scored": True, "scale": {"minimum": 1, "maximum": 5}},
            "reverse_four": {
                "reverse_scored": True,
                "options": [
                    {"value": 1, "label": "1"},
                    {"value": 2, "label": "2"},
                    {"value": 3, "label": "3"},
                    {"value": 4, "label": "4"},
                ],
            },
        }

    def test_known_answer_mean_reverses_item(self) -> None:
        frame = pd.DataFrame({"normal_item": [5, 4, 3], "reverse_item": [1, 2, 5]})
        scored, audit = apply_construct_scoring(
            frame,
            [
                {
                    "variable": "construct",
                    "method": "mean",
                    "source_variables": ["normal_item", "reverse_item"],
                    "minimum_answered": 2,
                }
            ],
            self.variables,
        )
        # Reverse item: 1->5, 2->4, 5->1. Means: (5+5)/2=5, (4+4)/2=4, (3+1)/2=2.
        self.assertEqual(scored["construct"].tolist(), [5.0, 4.0, 2.0])
        self.assertEqual(audit[0]["reverse_scored"][0]["variable"], "reverse_item")
        self.assertEqual(audit[0]["reverse_scored"][0]["minimum"], 1.0)
        self.assertEqual(audit[0]["reverse_scored"][0]["maximum"], 5.0)
        self.assertEqual(
            audit[0]["reverse_scored"][0]["formula"], "minimum + maximum - x"
        )

    def test_known_answer_sum_and_missing_handling(self) -> None:
        frame = pd.DataFrame(
            {
                "normal_item": [5.0, 4.0, np.nan],
                "reverse_item": [1.0, np.nan, 1.0],
            }
        )
        scored, _ = apply_construct_scoring(
            frame,
            [
                {
                    "variable": "sum_score",
                    "method": "sum",
                    "source_variables": ["normal_item", "reverse_item"],
                    "minimum_answered": 1,
                },
                {
                    "variable": "strict_sum",
                    "method": "sum",
                    "source_variables": ["normal_item", "reverse_item"],
                    "minimum_answered": 2,
                },
            ],
            self.variables,
        )
        # Reversed normal_item=5 + reverse_item: 1->5 => 10; row2 normal=4 reverse missing => 4.
        self.assertEqual(scored.loc[0, "sum_score"], 10.0)
        self.assertEqual(scored.loc[1, "sum_score"], 4.0)
        self.assertEqual(scored.loc[2, "sum_score"], 5.0)
        self.assertTrue(np.isnan(scored.loc[1, "strict_sum"]))
        self.assertEqual(scored.loc[0, "strict_sum"], 10.0)

    def test_options_range_reverse_scoring(self) -> None:
        series = pd.Series([1, 2, 4, np.nan])
        reversed_series, details = reverse_score_series(
            series, self.variables["reverse_four"], "reverse_four"
        )
        self.assertEqual(reversed_series.tolist()[:3], [4.0, 3.0, 1.0])
        self.assertTrue(np.isnan(reversed_series.iloc[3]))
        self.assertEqual(details["minimum"], 1.0)
        self.assertEqual(details["maximum"], 4.0)

    def test_reverse_scored_without_numeric_range_is_rejected(self) -> None:
        with self.assertRaisesRegex(MrpError, "reverse_scored variable"):
            reverse_score_series(
                pd.Series([1, 2]),
                {"reverse_scored": True, "options": [{"value": "a", "label": "A"}]},
                "bad",
            )

    def test_reverse_one_and_forward_five_share_the_same_construct_value(self) -> None:
        """1-5 scale: reverse item 1 and forward item 5 both score 5."""
        frame = pd.DataFrame({"normal_item": [5], "reverse_item": [1]})
        scored, _ = apply_construct_scoring(
            frame,
            [
                {
                    "variable": "construct",
                    "method": "mean",
                    "source_variables": ["normal_item", "reverse_item"],
                    "minimum_answered": 2,
                }
            ],
            self.variables,
        )
        self.assertEqual(scored["construct"].tolist(), [5.0])

    def test_option_values_and_scale_bounds_agree(self) -> None:
        self.assertEqual(option_values({"options": [{"value": 1}, {"value": 2}]}), [1, 2])
        self.assertEqual(
            option_values({"scale": {"minimum": 1, "maximum": 5}}), [1, 2, 3, 4, 5]
        )
        self.assertEqual(
            scale_bounds({"scale": {"minimum": 1, "maximum": 5}}, "v"), (1.0, 5.0)
        )


class SimulationScoringTests(unittest.TestCase):
    def _survey_spec(self) -> tuple[dict, dict, dict]:
        questionnaire = {
            "schema_version": "1.0",
            "status": "confirmed",
            "title": "测试问卷",
            "version": "1.0",
            "sections": [
                {
                    "id": "s1",
                    "title": "第一部分",
                    "items": [
                        {
                            "id": "Q1",
                            "text": "以下说法在多大程度上符合您的看法？",
                            "response_type": "matrix",
                            "required": True,
                            "scale": {"minimum": 1, "maximum": 5},
                            "construct": "perceived_value",
                            "matrix_rows": [
                                {"id": "Q1a", "variable": "value_1", "label": "条目一"},
                                {"id": "Q1b", "variable": "value_2", "label": "条目二"},
                                {"id": "Q1c", "variable": "value_3", "label": "条目三"},
                            ],
                        }
                    ],
                }
            ],
            "scoring": [
                {
                    "variable": "perceived_value",
                    "method": "mean",
                    "source_variables": ["value_1", "value_2", "value_3"],
                    "minimum_answered": 2,
                }
            ],
            "confirmed_at": "2026-12-18T00:00:00Z",
        }
        sampling = {"planned_sample_size": 100}
        plan = {
            "planned_sample_size": 100,
            "coverage_ratio": 1.0,
            "minimum_runnable_n": 50,
            "key_distributions": [],
            "construct_profiles": [],
            "technical_variables": [],
            "missingness": [],
            "text_policy": "blank",
            "seed": 20260710,
        }
        return questionnaire, sampling, plan

    def test_simulation_applies_reverse_flag_to_derived_scores(self) -> None:
        questionnaire, sampling, plan = self._survey_spec()
        questionnaire["sections"][0]["items"][0]["reverse_scored"] = True
        result = simulate_responses(plan, questionnaire, sampling, simulation_plan_sha256="abc")
        frame = result["frame"]
        source_mean = frame[["value_1", "value_2", "value_3"]].apply(
            pd.to_numeric, errors="coerce"
        ).mean(axis=1, skipna=True)
        expected = (6.0 - source_mean).round(4)
        pd.testing.assert_series_equal(
            frame["perceived_value"], expected, check_names=False
        )
        scoring_entry = next(
            entry for entry in result["scoring"] if entry["variable"] == "perceived_value"
        )
        self.assertEqual(len(scoring_entry["reverse_scored"]), 3)

    def test_simulation_is_deterministic_for_the_same_seed(self) -> None:
        questionnaire, sampling, plan = self._survey_spec()
        first = simulate_responses(plan, questionnaire, sampling, simulation_plan_sha256="abc")
        second = simulate_responses(plan, questionnaire, sampling, simulation_plan_sha256="abc")
        pd.testing.assert_frame_equal(first["frame"], second["frame"])
        self.assertEqual(
            list(first["frame"]["_data_origin"].unique()), ["simulated"]
        )
        self.assertTrue(
            (first["frame"]["_simulation_plan_sha256"] == "abc").all()
        )

    def test_simulation_rejects_size_mismatch_with_sampling_plan(self) -> None:
        questionnaire, sampling, plan = self._survey_spec()
        sampling["planned_sample_size"] = 120
        with self.assertRaisesRegex(MrpError, "planned_sample_size"):
            simulate_responses(plan, questionnaire, sampling, simulation_plan_sha256="abc")


if __name__ == "__main__":
    unittest.main()
