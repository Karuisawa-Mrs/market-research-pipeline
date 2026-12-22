"""Engine tests for the forecast command (Step 6)."""

from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from mrp.algorithms import forecast as forecast_engine
from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from tests.v2.execution import fixtures


def _monthly_frame(periods: int = 36) -> pd.DataFrame:
    months = pd.date_range("2021-01-01", periods=periods, freq="MS").strftime("%Y-%m-%d")
    sales = [
        round(100 + 2 * index + 8 * math.sin(2 * math.pi * index / 12) + 0.3 * ((-1) ** index), 3)
        for index in range(periods)
    ]
    return pd.DataFrame({"month": months, "sales": sales})


def _prepare(
    directory: str,
    *,
    frame: pd.DataFrame | None = None,
    methods: list[dict] | None = None,
    **overrides: object,
) -> tuple[Path, str, dict]:
    data = _monthly_frame() if frame is None else frame
    project, entry, gates = fixtures.tracked_project(Path(directory), data)
    submitted = fixtures.submit_and_confirm(
        project,
        plan_type="forecast",
        document=fixtures.forecast_plan(entry["path"], methods, **overrides),
        decision_id=gates["method"],
    )
    return project, submitted["plan"]["id"], gates


def _comparison() -> list[dict]:
    return [
        {
            "id": "naive",
            "type": "naive",
            "status": "ok",
            "forecast_count": 3,
            "failures": [],
            "model_settings": {"type": "naive", "uses_exogenous": False},
            "mae": 1.0,
            "rmse": 1.1,
            "mape": 1.2,
            "mase": 0.8,
        },
        {
            "id": "ses",
            "type": "ses",
            "status": "ok",
            "forecast_count": 3,
            "failures": [],
            "model_settings": {"type": "ses", "uses_exogenous": False},
            "mae": 0.5,
            "rmse": 0.6,
            "mape": 0.7,
            "mase": 0.4,
        },
    ]


def _details() -> list[dict]:
    return [
        {
            "id": "naive",
            "type": "naive",
            "status": "ok",
            "model_settings": {"type": "naive", "uses_exogenous": False},
            "details": {},
        },
        {
            "id": "ses",
            "type": "ses",
            "status": "ok",
            "model_settings": {"type": "ses", "uses_exogenous": False},
            "details": {},
        },
    ]


def _rows() -> list[dict]:
    return [
        {
            "method_id": "naive",
            "method_type": "naive",
            "timestamp": "2026-01-01T00:00:00",
            "horizon_step": step,
            "forecast": 100.0 + step,
            "interval_source": "residual_normal_approximation",
            "lower_80": 90.0 + step,
            "upper_80": 110.0 + step,
            "lower_95": 80.0 + step,
            "upper_95": 120.0 + step,
        }
        for step in (1, 2, 3)
    ]


class ForecastSuccessTests(unittest.TestCase):
    def test_forecast_success_registers_qualified_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            before = fixtures.state_of(project)
            output = commands.forecast_command(project, plan_id=plan_id)
            self.assertEqual(output["execution_status"], "succeeded")
            record = output["artifact"]
            self.assertEqual(record["kind"], "forecast_results")
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["produced_by"]["command"], "forecast")
            self.assertEqual(record["produced_by"]["plan_id"], plan_id)
            self.assertEqual(record["inputs"][0]["ref"], "IN-001")
            self.assertEqual(record["provenance"]["track"], "real")
            self.assertTrue((project / record["path"]).is_file())

            result = output["result"]
            self.assertEqual(result["execution_status"], "succeeded")
            self.assertEqual(result["target"], "sales")
            self.assertEqual(result["horizon"], 3)
            self.assertEqual(result["primary_metric"], "mase")
            self.assertEqual(result["selection_policy"], "best_by_metric")
            self.assertEqual(result["failed_models"], [])
            self.assertEqual(result["failed_backtests"], [])
            self.assertEqual(result["disclosures"], [])
            self.assertEqual(result["forecast_count"], 6)
            self.assertEqual(len(result["forecast_rows"]), 6)
            self.assertEqual(len(result["comparison"]), 2)
            self.assertEqual(len(result["model_details"]), 2)
            self.assertTrue(all(item["status"] == "succeeded" for item in result["comparison"]))
            self.assertTrue(all(item["status"] == "succeeded" for item in result["model_details"]))
            self.assertIn(result["selected_model"], {"naive", "ses"})
            self.assertEqual(result["plan"]["sha256"], before["plans"][-1]["sha256"])
            self.assertEqual(result["input"]["sha256"], before["inputs"][0]["sha256"])
            self.assertEqual(result["track"]["release_class"], "evidence")
            for row in result["forecast_rows"]:
                self.assertEqual(
                    {"lower_80", "upper_80", "lower_95", "upper_95"} - set(row), set()
                )
                self.assertLess(row["lower_95"], row["forecast"])
                self.assertLess(row["forecast"], row["upper_95"])

            after = fixtures.state_of(project)
            self.assertEqual(after["revision"], before["revision"] + 1)
            stored = fixtures.read_result(project, after, "forecast_results")
            self.assertEqual(stored["artifact_id"], record["id"])
            self.assertEqual(output["selected_model"], result["selected_model"])

    def test_sarima_order_and_seasonal_order_reach_the_result(self) -> None:
        methods = [
            {"id": "naive", "type": "naive"},
            {
                "id": "sarima",
                "type": "sarima",
                "order": [0, 0, 0],
                "seasonal_order": [0, 0, 0, 12],
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(
                directory,
                frame=_monthly_frame(30),
                methods=methods,
                backtest={"initial": 18, "horizon": 3, "step": 6},
            )
            output = commands.forecast_command(project, plan_id=plan_id)
        result = output["result"]
        details = next(item for item in result["model_details"] if item["id"] == "sarima")
        comparison = next(item for item in result["comparison"] if item["id"] == "sarima")
        self.assertEqual(details["status"], "succeeded")
        self.assertEqual(details["model_settings"]["order"], [0, 0, 0])
        self.assertEqual(details["model_settings"]["seasonal_order"], [0, 0, 0, 12])
        self.assertEqual(comparison["model_settings"]["order"], [0, 0, 0])
        self.assertEqual(comparison["model_settings"]["seasonal_order"], [0, 0, 0, 12])
        self.assertEqual(
            {row["method_id"] for row in result["forecast_rows"]}, {"naive", "sarima"}
        )


class ForecastOutcomeTests(unittest.TestCase):
    def test_partial_final_fit_is_disclosed_and_only_successful_model_selected(self) -> None:
        details = _details()
        details[1]["status"] = "error"
        details[1]["error"] = "simulated final smoothing failure"
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            with (
                mock.patch.object(
                    forecast_engine, "rolling_backtest", return_value=([], _comparison())
                ),
                mock.patch.object(
                    forecast_engine, "final_forecasts", return_value=(_rows(), details)
                ),
            ):
                with self.assertRaises(MrpError) as raised:
                    commands.forecast_command(project, plan_id=plan_id)
            error = raised.exception
            self.assertEqual(error.code, "EXECUTION_PARTIAL")
            self.assertEqual(error.exit_code, 4)
            self.assertEqual(error.details["selected_model"], "naive")
            self.assertEqual(error.details["failed_models"], ["ses"])
            self.assertEqual(error.details["failed_backtests"], [])
            self.assertTrue(error.details["disclosures"])

            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "forecast_results")
            self.assertEqual(record["status"], "partial")
            result = fixtures.read_result(project, state, "forecast_results")
            self.assertEqual(result["execution_status"], "partial")
            self.assertEqual(result["selected_model"], "naive")
            self.assertEqual(result["forecast_count"], 3)
            self.assertEqual(result["failed_models"][0]["id"], "ses")
            self.assertEqual(result["failed_models"][0]["status"], "failed")
            self.assertIn("simulated final smoothing failure", result["failed_models"][0]["error"])
            self.assertEqual(result["failed_backtests"], [])
            self.assertIn(
                "simulated final smoothing failure",
                next(item["error"] for item in result["model_details"] if item["id"] == "ses"),
            )
            self.assertEqual(
                [item["status"] for item in result["model_details"]], ["succeeded", "failed"]
            )
            self.assertEqual(
                [item["status"] for item in result["comparison"]], ["succeeded", "succeeded"]
            )
            self.assertTrue(any("ses" in line for line in result["disclosures"]))

    def test_all_final_fits_failing_records_failed_artifact_and_exit_4(self) -> None:
        details = _details()
        for item in details:
            item["status"] = "error"
            item["error"] = "simulated final fit failure"
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            with (
                mock.patch.object(
                    forecast_engine, "rolling_backtest", return_value=([], _comparison())
                ),
                mock.patch.object(
                    forecast_engine, "final_forecasts", return_value=([], details)
                ),
            ):
                with self.assertRaises(MrpError) as raised:
                    commands.forecast_command(project, plan_id=plan_id)
            error = raised.exception
            self.assertEqual(error.code, "FORECAST_FINAL_FIT_FAILED")
            self.assertEqual(error.exit_code, 4)
            self.assertEqual(error.details["status"], "failed")
            self.assertIsNone(error.details["selected_model"])
            self.assertEqual(error.details["failed_models"], ["naive", "ses"])
            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "forecast_results")
            self.assertEqual(record["status"], "failed")
            result = fixtures.read_result(project, state, "forecast_results")
            self.assertEqual(result["execution_status"], "failed")
            self.assertIsNone(result["selected_model"])
            self.assertEqual(result["forecast_count"], 0)
            self.assertEqual(result["forecast_rows"], [])
            self.assertEqual([item["id"] for item in result["failed_models"]], ["naive", "ses"])
            self.assertTrue(any("全部失败" in line for line in result["disclosures"]))

    def test_partial_backtest_without_model_failure_is_partial_in_the_engine(self) -> None:
        methods = [
            {"id": "naive", "type": "naive"},
            {"id": "seasonal_naive", "type": "seasonal_naive"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(
                directory,
                frame=_monthly_frame(24),
                methods=methods,
                backtest={"initial": 8, "horizon": 1, "step": 1},
            )
            with self.assertRaises(MrpError) as raised:
                commands.forecast_command(project, plan_id=plan_id)
            error = raised.exception
            self.assertEqual(error.code, "EXECUTION_PARTIAL")
            self.assertEqual(error.exit_code, 4)
            self.assertEqual(error.details["failed_models"], [])
            self.assertEqual(error.details["failed_backtests"], ["seasonal_naive"])
            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "forecast_results")
            self.assertEqual(record["status"], "partial")
            result = fixtures.read_result(project, state, "forecast_results")
            self.assertEqual(result["execution_status"], "partial")
            self.assertEqual(result["failed_models"], [])
            self.assertEqual(len(result["failed_backtests"]), 1)
            self.assertEqual(result["failed_backtests"][0]["id"], "seasonal_naive")
            self.assertEqual(result["failed_backtests"][0]["status"], "partial")
            self.assertTrue(result["failed_backtests"][0]["failures"])
            self.assertTrue(all(item["status"] == "succeeded" for item in result["model_details"]))
            self.assertIn(result["selected_model"], {"naive", "seasonal_naive"})
            self.assertTrue(any("回测部分失败" in line for line in result["disclosures"]))
            self.assertEqual(result["forecast_count"], 6)


class ForecastPreconditionTests(unittest.TestCase):
    def test_missing_naive_baseline_is_refused_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(
                directory, methods=[{"id": "ses", "type": "ses"}]
            )
            before = (project / "project.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.forecast_command(project, plan_id=plan_id)
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)
            self.assertEqual(raised.exception.exit_code, 2)
            self.assertEqual((project / "project.json").read_bytes(), before)
            self.assertEqual(len(fixtures.state_of(project)["artifacts"]), 2)

    def test_arima_without_explicit_order_is_refused_before_writing(self) -> None:
        methods = [{"id": "naive", "type": "naive"}, {"id": "arima", "type": "arima"}]
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory, methods=methods)
            with self.assertRaises(MrpError) as raised:
                commands.forecast_command(project, plan_id=plan_id)
        self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)
        self.assertEqual(raised.exception.exit_code, 2)

    def test_missing_95_interval_is_refused_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory, intervals=[0.8])
            with self.assertRaises(MrpError) as raised:
                commands.forecast_command(project, plan_id=plan_id)
        self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)

    def test_forecast_refuses_an_analysis_plan_type(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, entry, gates = fixtures.tracked_project(
                Path(directory), _monthly_frame()
            )
            submitted = fixtures.submit_and_confirm(
                project,
                plan_type="analysis",
                document=fixtures.analysis_plan(entry["path"]),
                decision_id=gates["method"],
            )
            with self.assertRaises(MrpError) as raised:
                commands.forecast_command(project, plan_id=submitted["plan"]["id"])
        self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)

    def test_future_exogenous_path_cannot_escape_the_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory, future_exogenous="../outside.csv")
            before = (project / "project.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.forecast_command(project, plan_id=plan_id)
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(raised.exception.exit_code, 2)
            self.assertEqual((project / "project.json").read_bytes(), before)

    def test_future_exogenous_file_is_recorded_with_its_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, entry, gates = fixtures.tracked_project(
                Path(directory), _monthly_frame()
            )
            future = Path(directory) / "future.csv"
            pd.DataFrame({"month": ["2024-01-01", "2024-02-01", "2024-03-01"]}).to_csv(
                future, index=False
            )
            inside = project / "inputs" / "future.csv"
            inside.write_bytes(future.read_bytes())
            submitted = fixtures.submit_and_confirm(
                project,
                plan_type="forecast",
                document=fixtures.forecast_plan(
                    entry["path"], future_exogenous="inputs/future.csv"
                ),
                decision_id=gates["method"],
            )
            output = commands.forecast_command(project, plan_id=submitted["plan"]["id"])
        record = output["result"]["future_exogenous"]
        self.assertEqual(record["path"], "inputs/future.csv")
        self.assertEqual(record["rows"], 3)
        self.assertEqual(len(record["sha256"]), 64)
        self.assertEqual(record["columns"], ["month"])


if __name__ == "__main__":
    unittest.main()
