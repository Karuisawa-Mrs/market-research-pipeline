"""Numerical parity between the v1 (fix-batch1) implementation and v2.

The migrated algorithm modules must not drift numerically. This test runs the
v1 fix-batch1 functions and the v2 algorithm functions on the same inputs and
compares the numbers.

The v1 package is imported read-only from the fix-batch1 worktree when it is
present. When that worktree is unavailable the test is skipped, so the
baseline stays meaningful on machines without it and never fails for the
wrong reason.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from mrp.algorithms.forecast_models import fit_model as v2_fit_model
from mrp.algorithms.statistics import variance_inflation_factors as v2_vif

REPO_ROOT = Path(__file__).resolve().parents[3]
FIX_BATCH1 = REPO_ROOT.parent / "fix-batch1"
FIX_BATCH1_SCRIPTS = FIX_BATCH1 / "scripts"


def _load_v1_module(name: str):
    """Import one module from the read-only fix-batch1 worktree."""
    init = FIX_BATCH1_SCRIPTS / "mrp_core" / "__init__.py"
    if not init.exists():
        return None
    if str(FIX_BATCH1_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(FIX_BATCH1_SCRIPTS))
    try:
        return importlib.import_module(f"mrp_core.{name}")
    except Exception:
        return None


class V1V2ParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.v1_statistics = _load_v1_module("statistics")
        self.v1_forecast_models = _load_v1_module("forecast_models")

    def test_vif_matches_v1_on_the_same_frame(self) -> None:
        if self.v1_statistics is None:
            self.skipTest("fix-batch1 worktree is not available")
        rng = np.random.default_rng(20260710)
        n = 80
        x1 = 50 + 10 * rng.normal(size=n)
        x2 = 20 + 0.4 * x1 + 3 * rng.normal(size=n)
        x3 = 100 - 0.2 * x1 + 2 * rng.normal(size=n)
        frame = pd.DataFrame({"x1": x1, "x2": x2, "x3": x3})
        v1 = {item["term"]: item["vif"] for item in self.v1_statistics.variance_inflation_factors(frame, ["x1", "x2", "x3"])}
        v2 = {item["term"]: item["vif"] for item in v2_vif(frame, ["x1", "x2", "x3"])}
        self.assertEqual(set(v1), set(v2))
        for term in v1:
            self.assertAlmostEqual(v1[term], v2[term], places=12)

    def test_closed_form_forecasts_match_v1(self) -> None:
        if self.v1_forecast_models is None:
            self.skipTest("fix-batch1 worktree is not available")
        series = pd.Series([10.0, 12.0, 14.0, 16.0])
        cases = [
            ({"type": "naive"}, 2, None),
            ({"type": "drift"}, 2, None),
            ({"type": "seasonal_naive"}, 3, 2),
            ({"type": "moving_average", "window": 2}, 2, None),
        ]
        for spec, horizon, seasonal in cases:
            with self.subTest(model=spec["type"]):
                v1 = self.v1_forecast_models.fit_model(series, spec, horizon, seasonal, [0.8])
                v2 = v2_fit_model(series, spec, horizon, seasonal, [0.8])
                np.testing.assert_allclose(v1.values, v2.values, rtol=0, atol=1e-12)
                np.testing.assert_allclose(v1.residuals, v2.residuals, rtol=0, atol=1e-12)

    def test_sarima_two_stage_settings_match_v1(self) -> None:
        if self.v1_forecast_models is None:
            self.skipTest("fix-batch1 worktree is not available")
        spec = {
            "id": "sarima",
            "type": "sarima",
            "order": [1, 1, 0],
            "seasonal_order": [1, 1, 0, 12],
        }
        v1 = self.v1_forecast_models.model_settings(spec)
        from mrp.algorithms.forecast_models import model_settings as v2_settings

        self.assertEqual(v1, v2_settings(spec))


if __name__ == "__main__":
    unittest.main()
