"""Known-answer tests for the migrated VIF implementation (S1-09).

Ported from fix-batch1 "tests/test_statistics_vif.py" and adapted to the v2
algorithm contracts: the v1 test called the project-level analysis runner,
while v2 keeps the VIF helper a pure function and the linear regression a
pure computation returning the public result contract.
"""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd
import statsmodels.api as sm

from mrp.algorithms.statistics import variance_inflation_factors
from mrp.algorithms.stats import linear_regression
from mrp.domain.errors import MrpError


class VifTests(unittest.TestCase):
    def setUp(self) -> None:
        rng = np.random.default_rng(20260710)
        n = 80
        x1 = 50 + 10 * rng.normal(size=n)
        x2 = 20 + 0.4 * x1 + 3 * rng.normal(size=n)
        x3 = 100 - 0.2 * x1 + 2 * rng.normal(size=n)
        error = rng.normal(size=n)
        y = 3 + 0.5 * x1 - 0.2 * x2 + 0.1 * x3 + error
        self.frame = pd.DataFrame({"y": y, "x1": x1, "x2": x2, "x3": x3})

    def _manual_vif(self, target: str, others: list[str]) -> float:
        design = sm.add_constant(self.frame[others], has_constant="add")
        r_squared = sm.OLS(self.frame[target], design).fit().rsquared
        return 1.0 / (1.0 - r_squared)

    def test_vif_matches_manual_ols_with_intercept(self) -> None:
        result = variance_inflation_factors(self.frame, ["x1", "x2", "x3"])
        by_term = {item["term"]: item["vif"] for item in result}
        self.assertEqual(set(by_term), {"x1", "x2", "x3"})
        self.assertAlmostEqual(by_term["x1"], self._manual_vif("x1", ["x2", "x3"]), places=8)
        self.assertAlmostEqual(by_term["x2"], self._manual_vif("x2", ["x1", "x3"]), places=8)
        self.assertAlmostEqual(by_term["x3"], self._manual_vif("x3", ["x1", "x2"]), places=8)

    def test_intercept_prevents_false_collinearity_from_nonzero_means(self) -> None:
        # Predictors with large nonzero means are nearly orthogonal after centering.
        frame = pd.DataFrame(
            {
                "a": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
                "b": [200.0, 198.0, 202.0, 199.0, 201.0, 203.0],
            }
        )
        vif = variance_inflation_factors(frame, ["a", "b"])
        design = sm.add_constant(frame[["b"]], has_constant="add")
        expected = 1.0 / (1.0 - sm.OLS(frame["a"], design).fit().rsquared)
        self.assertAlmostEqual(vif[0]["vif"], expected, places=8)
        self.assertLess(vif[0]["vif"], 10.0)

    def test_linear_regression_reports_intercept_based_vif(self) -> None:
        result = linear_regression(
            self.frame,
            {
                "id": "reg",
                "type": "linear_regression",
                "outcome": "y",
                "predictors": ["x1", "x2", "x3"],
            },
        )
        by_term = result["diagnostics"]["vif"]
        self.assertNotIn("const", by_term)
        self.assertAlmostEqual(
            by_term["x1"], self._manual_vif("x1", ["x2", "x3"]), places=8
        )
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["method_id"], "reg")

    def test_review_case_vif_57_13_becomes_1_6977(self) -> None:
        """Reproduce the review case: 57.13 without intercept, 1.6977 with it."""
        rng = np.random.default_rng(9)
        n = 80
        z1 = rng.normal(size=n)
        noise = rng.normal(size=n)
        rho = 0.64138587
        offset = 6.28291132
        z2 = rho * z1 + np.sqrt(1 - rho**2) * noise
        frame = pd.DataFrame({"x1": offset + z1, "x2": offset + z2})

        # The review case contrasted an unprecedentedly high no-intercept VIF
        # (about 57) with the correct intercept VIF (about 1.70). We assert the
        # product's own output against the analytic two-predictor formula
        # 1 / (1 - r^2), not against statsmodels' private no-intercept
        # implementation, whose answer varies between supported releases.
        correlation = float(np.corrcoef(frame["x1"], frame["x2"])[0, 1])
        expected_with_intercept = 1.0 / (1.0 - correlation**2)
        self.assertAlmostEqual(expected_with_intercept, 1.6977, places=4)
        by_term = {item["term"]: item["vif"] for item in variance_inflation_factors(frame, ["x1", "x2"])}
        self.assertAlmostEqual(by_term["x1"], expected_with_intercept, places=8)
        self.assertAlmostEqual(by_term["x2"], expected_with_intercept, places=8)

    def test_single_predictor_returns_empty_vif_list(self) -> None:
        self.assertEqual(variance_inflation_factors(self.frame, ["x1"]), [])

    def test_linear_regression_missing_column_raises_structured_error(self) -> None:
        with self.assertRaises(MrpError) as caught:
            linear_regression(
                self.frame,
                {
                    "id": "reg",
                    "type": "linear_regression",
                    "outcome": "y",
                    "predictors": ["x1", "missing_column"],
                },
            )
        payload = caught.exception.to_dict()
        self.assertEqual(payload["code"], "INVALID_ARGUMENT")
        self.assertTrue(payload["object"])
        self.assertTrue(payload["reason"])
        self.assertTrue(payload["fix"])


if __name__ == "__main__":
    unittest.main()
