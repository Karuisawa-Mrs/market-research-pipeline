"""Execution status semantics for partial backtests (S1-04, Step 6)."""

from __future__ import annotations

import unittest

from mrp.algorithms.forecast_models import forecast_execution_status, select_model


def _comparison() -> list[dict]:
    return [
        {"id": "naive", "status": "ok", "mase": 0.8},
        {"id": "sarima", "status": "ok", "mase": 0.5},
    ]


def _details() -> list[dict]:
    return [
        {"id": "naive", "status": "ok"},
        {"id": "sarima", "status": "ok"},
    ]


class ForecastExecutionStatusTests(unittest.TestCase):
    def test_all_final_ok_and_all_backtest_ok_is_succeeded(self) -> None:
        self.assertEqual(forecast_execution_status(_comparison(), _details()), "succeeded")

    def test_partial_backtest_degrades_an_otherwise_ok_run_to_partial(self) -> None:
        comparison = _comparison()
        comparison[0]["status"] = "partial"
        self.assertEqual(forecast_execution_status(comparison, _details()), "partial")

    def test_failed_backtest_degrades_an_otherwise_ok_run_to_partial(self) -> None:
        comparison = _comparison()
        comparison[0]["status"] = "error"
        self.assertEqual(forecast_execution_status(comparison, _details()), "partial")

    def test_failed_final_fit_degrades_the_run_to_partial(self) -> None:
        details = _details()
        details[1]["status"] = "error"
        self.assertEqual(forecast_execution_status(_comparison(), details), "partial")

    def test_all_final_fits_failed_or_no_details_is_failed(self) -> None:
        details = _details()
        for item in details:
            item["status"] = "error"
        self.assertEqual(forecast_execution_status(_comparison(), details), "failed")
        self.assertEqual(forecast_execution_status(_comparison(), []), "failed")

    def test_not_backtested_judgmental_model_does_not_degrade_the_status(self) -> None:
        comparison = [
            {"id": "naive", "status": "ok", "mase": 0.8},
            {"id": "expert", "status": "not_backtested"},
        ]
        details = [{"id": "naive", "status": "ok"}, {"id": "expert", "status": "ok"}]
        self.assertEqual(forecast_execution_status(comparison, details), "succeeded")

    def test_selection_ignores_a_failed_final_fit_even_with_the_best_metric(self) -> None:
        details = _details()
        details[1]["status"] = "error"
        self.assertEqual(
            select_model(_comparison(), details, "mase", "best_by_metric"), "naive"
        )

    def test_partial_backtest_model_can_still_be_selected_if_its_final_fit_succeeded(self) -> None:
        comparison = _comparison()
        comparison[1]["status"] = "partial"
        self.assertEqual(
            select_model(comparison, _details(), "mase", "best_by_metric"), "sarima"
        )


if __name__ == "__main__":
    unittest.main()
