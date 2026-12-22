"""CLI subprocess contracts for the analyze command (Step 6)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from mrp.engine import commands
from tests.v2.execution import fixtures
from tests.v2.helpers import parse_stdout, run_cli


def _frame() -> pd.DataFrame:
    return pd.DataFrame({"x": list(range(1, 13)), "y": [2, 4, 5, 4, 6, 8, 9, 8, 10, 12, 13, 12]})


def _plan_project(directory: str, methods: list[dict] | None = None) -> tuple[Path, str]:
    project, entry, gates = fixtures.tracked_project(Path(directory), _frame())
    submitted = fixtures.submit_and_confirm(
        project,
        plan_type="analysis",
        document=fixtures.analysis_plan(entry["path"], methods),
        decision_id=gates["method"],
    )
    return project, submitted["plan"]["id"]


class AnalyzeCliTests(unittest.TestCase):
    def test_analyze_success_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id = _plan_project(directory)
            completed = run_cli("analyze", "--dir", str(project), "--plan", plan_id)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        envelope = parse_stdout(completed)
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["command"], "analyze")
        result = envelope["result"]
        self.assertEqual(result["execution_status"], "succeeded")
        self.assertEqual(result["artifact"]["kind"], "analysis_results")
        self.assertEqual(result["artifact"]["status"], "succeeded")
        self.assertEqual(result["result"]["failed_methods"], [])
        self.assertEqual(result["result"]["multiplicity_disclosure"], (
            "未做多重比较校正；本说明仅作披露，不改变 p 值。"
        ))
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_analyze_partial_exits_4_with_disclosure_error_details(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            methods = [
                {
                    "id": "describe",
                    "type": "descriptive",
                    "rationale": "描述样本。",
                    "variables": ["x", "y"],
                },
                {
                    "id": "broken",
                    "type": "correlation",
                    "rationale": "缺失列以触发部分失败。",
                    "x": "missing_a",
                    "y": "missing_b",
                },
            ]
            project, plan_id = _plan_project(directory, methods)
            completed = run_cli("analyze", "--dir", str(project), "--plan", plan_id)
            self.assertEqual(completed.returncode, 4, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            error = envelope["error"]
            self.assertEqual(error["code"], "EXECUTION_PARTIAL")
            self.assertEqual(error["object"], plan_id)
            self.assertEqual(error["details"]["status"], "partial")
            self.assertEqual(error["details"]["failed_methods"], ["broken"])
            self.assertTrue(error["fix"])
            self.assertTrue(error["details"]["disclosures"])
            self.assertTrue(
                (project / error["details"]["artifact_path"]).is_file()
            )
            state = fixtures.state_of(project)
            self.assertEqual(
                fixtures.latest_artifact(state, "analysis_results")["status"], "partial"
            )
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_analyze_all_failed_exits_4_and_records_failed_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            methods = [
                {
                    "id": "broken",
                    "type": "correlation",
                    "rationale": "缺失列以触发全失败。",
                    "x": "missing_a",
                    "y": "missing_b",
                }
            ]
            project, plan_id = _plan_project(directory, methods)
            completed = run_cli("analyze", "--dir", str(project), "--plan", plan_id)
            self.assertEqual(completed.returncode, 4, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            self.assertEqual(envelope["error"]["code"], "ALL_METHODS_FAILED")
            self.assertEqual(envelope["error"]["details"]["status"], "failed")
            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "analysis_results")
            self.assertEqual(record["status"], "failed")
            self.assertTrue((project / record["path"]).is_file())
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_analyze_refuses_unconfirmed_plan_with_exit_3(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, entry, _gates = fixtures.tracked_project(Path(directory), _frame())
            path = fixtures.write_json(
                project / "drafts" / "analysis-draft.json",
                fixtures.analysis_plan(entry["path"]),
            )
            submitted = commands.plan_submit_command(
                project, plan_type="analysis", plan_file=path
            )
            completed = run_cli(
                "analyze", "--dir", str(project), "--plan", submitted["plan"]["id"]
            )
        self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
        envelope = parse_stdout(completed)
        self.assertFalse(envelope["ok"])
        self.assertEqual(envelope["error"]["code"], "PLAN_NOT_CONFIRMED")


if __name__ == "__main__":
    unittest.main()
