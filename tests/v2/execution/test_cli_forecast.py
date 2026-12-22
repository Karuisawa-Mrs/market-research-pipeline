"""CLI contract tests for the forecast command (Step 6)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from mrp.algorithms import forecast as forecast_engine
from mrp.cli.main import main
from tests.v2.execution import fixtures
from tests.v2.execution.test_forecast import _comparison, _details, _monthly_frame
from tests.v2.helpers import parse_stdout, run_cli


def _plan_project(
    directory: str,
    *,
    frame: pd.DataFrame | None = None,
    methods: list[dict] | None = None,
    **overrides: object,
) -> tuple[Path, str]:
    project, entry, gates = fixtures.tracked_project(
        Path(directory), _monthly_frame() if frame is None else frame
    )
    submitted = fixtures.submit_and_confirm(
        project,
        plan_type="forecast",
        document=fixtures.forecast_plan(entry["path"], methods, **overrides),
        decision_id=gates["method"],
    )
    return project, submitted["plan"]["id"]


class ForecastCliTests(unittest.TestCase):
    def test_forecast_success_envelope_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id = _plan_project(directory)
            completed = run_cli("forecast", "--dir", str(project), "--plan", plan_id)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        envelope = parse_stdout(completed)
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["command"], "forecast")
        result = envelope["result"]
        self.assertEqual(result["execution_status"], "succeeded")
        self.assertEqual(result["artifact"]["kind"], "forecast_results")
        self.assertEqual(result["artifact"]["status"], "succeeded")
        self.assertIn(result["selected_model"], {"naive", "ses"})
        self.assertEqual(result["result"]["forecast_count"], 6)
        self.assertEqual(result["result"]["failed_models"], [])
        self.assertEqual(result["result"]["disclosures"], [])
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_forecast_partial_backtest_exits_4_with_disclosure(self) -> None:
        methods = [
            {"id": "naive", "type": "naive"},
            {"id": "seasonal_naive", "type": "seasonal_naive"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id = _plan_project(
                directory,
                frame=_monthly_frame(24),
                methods=methods,
                backtest={"initial": 8, "horizon": 1, "step": 1},
            )
            completed = run_cli("forecast", "--dir", str(project), "--plan", plan_id)
            self.assertEqual(completed.returncode, 4, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            error = envelope["error"]
            self.assertEqual(error["code"], "EXECUTION_PARTIAL")
            self.assertEqual(error["object"], plan_id)
            self.assertEqual(error["details"]["status"], "partial")
            self.assertEqual(error["details"]["failed_models"], [])
            self.assertEqual(error["details"]["failed_backtests"], ["seasonal_naive"])
            self.assertTrue(error["details"]["disclosures"])
            self.assertTrue(error["fix"])
            self.assertTrue((project / error["details"]["artifact_path"]).is_file())
            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "forecast_results")
            self.assertEqual(record["status"], "partial")
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_forecast_all_final_fits_failing_cli_returns_exit_4(self) -> None:
        details = _details()
        for item in details:
            item["status"] = "error"
            item["error"] = "simulated final fit failure"
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id = _plan_project(directory)
            out = io.StringIO()
            err = io.StringIO()
            with (
                mock.patch.object(
                    forecast_engine, "rolling_backtest", return_value=([], _comparison())
                ),
                mock.patch.object(
                    forecast_engine, "final_forecasts", return_value=([], details)
                ),
            ):
                code = main(
                    ["forecast", "--dir", str(project), "--plan", plan_id],
                    stdout=out,
                    stderr=err,
                )
        self.assertEqual(code, 4)
        envelope = json.loads(out.getvalue())
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["error"]["code"], "FORECAST_FINAL_FIT_FAILED")
        self.assertEqual(envelope["error"]["details"]["failed_models"], ["naive", "ses"])
        self.assertIsNone(envelope["error"]["details"]["selected_model"])
        self.assertTrue(envelope["error"]["details"]["artifact_path"])
        self.assertEqual(err.getvalue(), "")

    def test_forecast_gate_failure_exits_2_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id = _plan_project(
                directory, methods=[{"id": "ses", "type": "ses"}]
            )
            completed = run_cli("forecast", "--dir", str(project), "--plan", plan_id)
        self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
        envelope = parse_stdout(completed)
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["error"]["code"], "SCHEMA_INVALID")
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)


if __name__ == "__main__":
    unittest.main()
