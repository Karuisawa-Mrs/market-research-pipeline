"""SARIMA consistency and forecast plan gate tests (S1-03, S1-12).

Ported from fix-batch1 "tests/test_forecast_sarima.py" and
"tests/test_forecast_gate.py", adapted to the v2 algorithm library: the v1
tests drove the project-level forecast runner, while v2 keeps the backtest and
the final fit as pure functions that return rows and model details.
"""

from __future__ import annotations

import unittest
from unittest import mock

import numpy as np
import pandas as pd

from mrp.algorithms import forecast_models
from mrp.algorithms.forecast import final_forecasts, rolling_backtest
from mrp.algorithms.forecast_models import fit_model, validate_forecast_plan_gate
from mrp.domain.errors import ErrorCode, MrpError


class _FakeForecastResult:
    def __init__(self, horizon: int) -> None:
        self.predicted_mean = np.arange(1, horizon + 1, dtype=float)

    def conf_int(self, alpha: float) -> np.ndarray:
        return np.column_stack([self.predicted_mean - 1, self.predicted_mean + 1])


class _FakeFitted:
    resid = np.zeros(12)
    aic = 1.0
    params = {}

    def __init__(self, horizon: int) -> None:
        self.horizon = horizon

    def get_forecast(self, steps: int, exog=None):
        captured[-1]["forecast_exog"] = exog
        return _FakeForecastResult(steps)


class _FakeSARIMAX:
    def __init__(
        self,
        values,
        exog=None,
        order=None,
        seasonal_order=None,
        trend=None,
        **kwargs,
    ) -> None:
        captured.append(
            {
                "values": len(values),
                "exog": exog,
                "order": order,
                "seasonal_order": seasonal_order,
                "trend": trend,
            }
        )

    def fit(self, **kwargs) -> _FakeFitted:
        return _FakeFitted(horizon=3)


captured: list[dict] = []


def _plan(methods: list[dict], intervals: list[float] | None = None) -> dict:
    return {
        "methods": methods,
        "intervals": [0.8, 0.95] if intervals is None else intervals,
        "seasonal_period": 12,
    }


class SarimaConsistencyTests(unittest.TestCase):
    def setUp(self) -> None:
        captured.clear()

    def _assert_no_exogenous(self) -> None:
        for entry in captured:
            self.assertIsNone(entry["exog"])
            self.assertIsNone(entry.get("forecast_exog"))

    def test_sarima_ignores_exogenous_in_fit_model(self) -> None:
        train = pd.Series(np.arange(1.0, 25.0))
        external = pd.DataFrame({"promotion": np.ones(24)})
        future = pd.DataFrame({"promotion": np.ones(3)})
        spec = {
            "id": "sarima",
            "type": "sarima",
            "order": [1, 0, 0],
            "seasonal_order": [1, 0, 0, 4],
        }
        with mock.patch.object(forecast_models, "SARIMAX", _FakeSARIMAX):
            result = fit_model(
                train,
                spec,
                3,
                4,
                [0.8, 0.95],
                exog_train=external,
                exog_future=future,
            )
        self.assertEqual(len(captured), 1)
        self._assert_no_exogenous()
        self.assertFalse(result.details["uses_exogenous"])

    def test_dynamic_regression_keeps_exogenous(self) -> None:
        train = pd.Series(np.arange(1.0, 25.0))
        external = pd.DataFrame({"promotion": np.ones(24)})
        future = pd.DataFrame({"promotion": np.ones(3)})
        spec = {
            "id": "dynamic",
            "type": "dynamic_regression",
            "order": [1, 0, 0],
            "seasonal_order": [1, 0, 0, 4],
            "trend": "c",
        }
        with mock.patch.object(forecast_models, "SARIMAX", _FakeSARIMAX):
            result = fit_model(
                train,
                spec,
                3,
                4,
                [0.8, 0.95],
                exog_train=external,
                exog_future=future,
            )
        self.assertEqual(len(captured), 1)
        self.assertIsNotNone(captured[0]["exog"])
        self.assertIsNotNone(captured[0]["forecast_exog"])
        self.assertTrue(result.details["uses_exogenous"])

    def test_backtest_and_final_share_sarima_model_settings(self) -> None:
        dates = pd.date_range("2020-01-01", periods=20, freq="MS")
        prepared = pd.DataFrame(
            {"sales": np.sin(np.arange(20)) * 10 + 100, "promotion": np.arange(20) % 2},
            index=dates,
        )
        methods = [
            {
                "id": "sarima",
                "type": "sarima",
                "order": [1, 0, 0],
                "seasonal_order": [1, 0, 0, 4],
            }
        ]
        plan = {
            "target": "sales",
            "horizon": 2,
            "intervals": [0.8, 0.95],
            "seasonal_period": 4,
            "exogenous": ["promotion"],
            "frequency": "MS",
            "methods": methods,
        }
        with mock.patch.object(forecast_models, "SARIMAX", _FakeSARIMAX):
            _, comparison = rolling_backtest(
                prepared,
                "sales",
                methods,
                {"initial": 12, "horizon": 2, "step": 4},
                4,
                [0.8, 0.95],
                ["promotion"],
            )
            rows, model_details = final_forecasts(prepared, plan)
        self.assertTrue(rows)
        self.assertEqual(comparison[0]["status"], "ok")
        self.assertEqual(model_details[0]["status"], "ok")
        self.assertEqual(
            comparison[0]["model_settings"],
            model_details[0]["model_settings"],
        )
        self.assertEqual(model_details[0]["model_settings"]["order"], [1, 0, 0])
        self.assertEqual(
            model_details[0]["model_settings"]["seasonal_order"], [1, 0, 0, 4]
        )
        self._assert_no_exogenous()


class ForecastGateTests(unittest.TestCase):
    def test_requires_naive_baseline(self) -> None:
        plan = _plan([{"id": "ses", "type": "ses"}, {"id": "holt", "type": "holt"}])
        with self.assertRaisesRegex(MrpError, "naive baseline"):
            validate_forecast_plan_gate(plan)

    def test_requires_both_80_and_95_intervals(self) -> None:
        plan = _plan([{"id": "naive", "type": "naive"}], intervals=[0.8])
        with self.assertRaisesRegex(MrpError, "80% and 95%"):
            validate_forecast_plan_gate(plan)

    def test_arima_requires_explicit_order(self) -> None:
        plan = _plan(
            [
                {"id": "naive", "type": "naive"},
                {"id": "arima", "type": "arima"},
            ]
        )
        with self.assertRaisesRegex(MrpError, "explicit order"):
            validate_forecast_plan_gate(plan)

    def test_sarima_requires_explicit_order_and_seasonal_order(self) -> None:
        plan = _plan(
            [
                {"id": "naive", "type": "naive"},
                {"id": "sarima", "type": "sarima", "order": [1, 1, 0]},
            ]
        )
        with self.assertRaisesRegex(MrpError, "explicit seasonal_order"):
            validate_forecast_plan_gate(plan)
        plan = _plan(
            [
                {"id": "naive", "type": "naive"},
                {
                    "id": "sarima",
                    "type": "sarima",
                    "order": [1, 1, 0],
                    "seasonal_order": [1, 1, 0, 12],
                },
            ]
        )
        validate_forecast_plan_gate(plan)

    def test_dynamic_regression_requires_explicit_orders(self) -> None:
        plan = _plan(
            [
                {"id": "naive", "type": "naive"},
                {"id": "dynamic", "type": "dynamic_regression"},
            ]
        )
        with self.assertRaisesRegex(MrpError, "explicit order"):
            validate_forecast_plan_gate(plan)

    def test_fit_model_does_not_silently_default_arima_order(self) -> None:
        series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
        with self.assertRaisesRegex(MrpError, "explicit order"):
            fit_model(series, {"id": "arima", "type": "arima"}, 2, None, [0.8, 0.95])

    def test_gate_errors_are_structured_objects(self) -> None:
        plan = _plan([{"id": "ses", "type": "ses"}])
        with self.assertRaises(MrpError) as caught:
            validate_forecast_plan_gate(plan)
        payload = caught.exception.to_dict()
        self.assertEqual(payload["code"], ErrorCode.SCHEMA_INVALID.value)
        self.assertTrue(payload["object"])
        self.assertTrue(payload["reason"])
        self.assertTrue(payload["fix"])


if __name__ == "__main__":
    unittest.main()
