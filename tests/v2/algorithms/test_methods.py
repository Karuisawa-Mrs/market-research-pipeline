"""Coverage and contract tests for the retained method and model sets.

The design keeps fifteen statistical methods and eleven forecast models
unchanged (section 2.3). These tests pin that set, assert that every method
returns the public result contract, and assert that the algorithm layer stays
pure: no file writes, no project paths, no engine or CLI imports.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from mrp.algorithms.contracts import validate_result
from mrp.algorithms.forecast_models import fit_model, model_settings, uses_exogenous
from mrp.algorithms.stats import METHODS, execute_method
from mrp.domain.errors import ErrorCode, MrpError

ALGORITHMS_DIR = Path(__file__).resolve().parents[3] / "src" / "mrp" / "algorithms"
FORECAST_MODELS = (
    "judgmental",
    "naive",
    "seasonal_naive",
    "drift",
    "moving_average",
    "ses",
    "holt",
    "holt_winters",
    "arima",
    "sarima",
    "dynamic_regression",
)


class MethodSetTests(unittest.TestCase):
    def test_fifteen_statistical_methods_are_retained(self) -> None:
        self.assertEqual(len(METHODS), 15)
        self.assertEqual(
            set(METHODS),
            {
                "descriptive",
                "weighted_estimate",
                "t_test",
                "paired_t_test",
                "mann_whitney",
                "wilcoxon",
                "anova",
                "kruskal",
                "chi_square",
                "correlation",
                "linear_regression",
                "logistic_regression",
                "reliability",
                "factor_analysis",
                "kmeans",
            },
        )

    def test_eleven_forecast_models_are_retained(self) -> None:
        self.assertEqual(len(FORECAST_MODELS), 11)
        for model in FORECAST_MODELS:
            self.assertTrue(uses_exogenous(model) == (model == "dynamic_regression"))

    def test_unsupported_method_is_rejected(self) -> None:
        with self.assertRaises(MrpError) as caught:
            execute_method(
                pd.DataFrame({"x": [1, 2, 3]}), {"id": "m", "type": "deep_learning"}
            )
        self.assertEqual(
            caught.exception.to_dict()["code"], ErrorCode.INVALID_ARGUMENT.value
        )


class ResultContractTests(unittest.TestCase):
    def _frame(self) -> pd.DataFrame:
        rng = np.random.default_rng(11)
        n = 60
        x1 = 50 + 10 * rng.normal(size=n)
        x2 = 20 + 0.4 * x1 + 3 * rng.normal(size=n)
        y = (rng.normal(size=n) > 0).astype(int)
        return pd.DataFrame(
            {
                "x1": x1,
                "x2": x2,
                "x3": rng.normal(size=n),
                "y": y,
                "g": np.where(y == 1, "a", "b"),
                "w": rng.uniform(0.5, 1.5, size=n),
            }
        )

    def test_executed_method_returns_a_valid_result_contract(self) -> None:
        frame = self._frame()
        specs = [
            {"id": "desc", "type": "descriptive", "variables": ["x1", "g"]},
            {"id": "wtd", "type": "weighted_estimate", "variables": ["x1"]},
            {"id": "tt", "type": "t_test", "outcome": "x1", "group": "g"},
            {"id": "mw", "type": "mann_whitney", "outcome": "x1", "group": "g"},
            {"id": "pt", "type": "paired_t_test", "x": "x1", "y": "x3"},
            {"id": "wil", "type": "wilcoxon", "x": "x1", "y": "x3"},
            {"id": "ano", "type": "anova", "outcome": "x1", "group": "g"},
            {"id": "kru", "type": "kruskal", "outcome": "x1", "group": "g"},
            {"id": "chi", "type": "chi_square", "x": "g", "y": "y"},
            {"id": "cor", "type": "correlation", "x": "x1", "y": "x3"},
            {"id": "reg", "type": "linear_regression", "outcome": "x3", "predictors": ["x1", "x2"]},
            {"id": "log", "type": "logistic_regression", "outcome": "y", "predictors": ["x1"]},
            {"id": "rel", "type": "reliability", "variables": ["x1", "x2", "x3"]},
            {"id": "fac", "type": "factor_analysis", "variables": ["x1", "x2", "x3"]},
            {"id": "km", "type": "kmeans", "variables": ["x1", "x2"], "n_clusters": 3},
        ]
        self.assertEqual(len(specs), 15)
        for spec in specs:
            with self.subTest(method=spec["type"]):
                result = execute_method(frame, spec, "w")
                self.assertEqual(result["status"], "succeeded")
                self.assertEqual(result["method_id"], spec["id"])
                self.assertEqual(result["method"], spec["type"])
                self.assertEqual(validate_result(result), result)


class AlgorithmPurityTests(unittest.TestCase):
    def test_algorithm_modules_do_not_import_engine_or_cli(self) -> None:
        forbidden = ("mrp.engine", "mrp.cli", "mrp_core")
        for path in sorted(ALGORITHMS_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported: list[str] = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.append(node.module)
            for name in imported:
                for prefix in forbidden:
                    self.assertFalse(
                        name.startswith(prefix),
                        f"{path.name} must not import {name}",
                    )

    def test_algorithm_modules_do_not_open_files_or_write_paths(self) -> None:
        forbidden_calls = {"open", "write_text", "write_bytes", "to_csv", "to_excel", "mkdir"}
        for path in sorted(ALGORITHMS_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = node.func
                    name = getattr(func, "attr", None) or getattr(func, "id", None)
                    self.assertNotIn(
                        name,
                        forbidden_calls,
                        f"{path.name} must not perform file IO via {name}",
                    )


class ModelSettingsTests(unittest.TestCase):
    def test_sarima_settings_record_order_seasonal_order_and_exogenous_flag(self) -> None:
        spec = {
            "id": "sarima",
            "type": "sarima",
            "order": [1, 1, 0],
            "seasonal_order": [1, 1, 0, 12],
        }
        settings = model_settings(spec)
        self.assertEqual(settings["order"], [1, 1, 0])
        self.assertEqual(settings["seasonal_order"], [1, 1, 0, 12])
        self.assertFalse(settings["uses_exogenous"])

    def test_closed_form_baselines_match_known_values(self) -> None:
        series = pd.Series([10.0, 12.0, 14.0, 16.0])
        naive = fit_model(series, {"type": "naive"}, 2, None, [0.8])
        drift = fit_model(series, {"type": "drift"}, 2, None, [0.8])
        seasonal = fit_model(series, {"type": "seasonal_naive"}, 3, 2, [0.8])
        np.testing.assert_allclose(naive.values, [16.0, 16.0])
        np.testing.assert_allclose(drift.values, [18.0, 20.0])
        np.testing.assert_allclose(seasonal.values, [14.0, 16.0, 14.0])


if __name__ == "__main__":
    unittest.main()
