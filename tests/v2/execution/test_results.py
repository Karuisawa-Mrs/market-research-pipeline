"""Unit tests for the result publication layer (Step 6)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from mrp.domain.hashing import sha256_bytes
from mrp.engine import registry, results
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import review_entry
from tests.v2.execution import fixtures


def _small_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "x": list(range(1, 13)),
            "y": [2, 4, 5, 4, 6, 8, 9, 8, 10, 12, 13, 12],
        }
    )


def _report() -> dict[str, object]:
    return {
        "track": "real",
        "origin": "real",
        "release_class": "evidence",
        "provenance_chain": [],
    }


def _configuration(project: Path) -> tuple[dict[str, object], dict[str, object]]:
    state = fixtures.state_of(project)
    dataset = state["inputs"][0]
    plan = next(item for item in state["plans"] if item["type"] == "analysis")
    return state, {"dataset": dataset, "plan": plan}


class JsonSafeTests(unittest.TestCase):
    def test_json_safe_unwraps_numpy_and_strict_json_rejects_nothing(self) -> None:
        safe = results.json_safe(
            {
                "scalar": np.int64(3),
                "value": np.float64(2.5),
                "nan": float("nan"),
                "tuple": (1, "two"),
                "path": Path("artifacts/result.json"),
            }
        )
        self.assertEqual(safe["scalar"], 3)
        self.assertEqual(safe["value"], 2.5)
        self.assertIsNone(safe["nan"])
        self.assertEqual(safe["tuple"], [1, "two"])
        self.assertEqual(Path(safe["path"]), Path("artifacts/result.json"))
        json.dumps(safe, allow_nan=False)


class DisclosureTests(unittest.TestCase):
    def test_success_has_no_disclosure(self) -> None:
        self.assertEqual(results.disclosure_lines("analyze", "succeeded"), [])
        self.assertEqual(results.disclosure_lines("forecast", "succeeded"), [])

    def test_analysis_partial_lists_failed_methods_and_requires_disclosure(self) -> None:
        lines = results.disclosure_lines(
            "analyze", "partial", failed_methods=["broken", "other"]
        )
        self.assertEqual(len(lines), 1)
        self.assertIn("broken", lines[0])
        self.assertIn("other", lines[0])
        self.assertIn("partial", lines[0])
        self.assertIn("披露", lines[0])

    def test_analysis_failed_forbids_conclusions(self) -> None:
        lines = results.disclosure_lines("analyze", "failed", failed_methods=["broken"])
        self.assertEqual(len(lines), 1)
        self.assertIn("全部失败", lines[0])
        self.assertIn("禁止", lines[0])
        self.assertIn("broken", lines[0])

    def test_forecast_partial_carries_both_model_and_backtest_failures(self) -> None:
        lines = results.disclosure_lines(
            "forecast",
            "partial",
            failed_models=["ses"],
            failed_backtests=["seasonal_naive"],
        )
        joined = "\n".join(lines)
        self.assertEqual(len(lines), 2)
        self.assertIn("ses", joined)
        self.assertIn("seasonal_naive", joined)
        self.assertIn("partial", joined)

    def test_forecast_failed_forbids_conclusions(self) -> None:
        lines = results.disclosure_lines("forecast", "failed", failed_models=["ses"])
        self.assertEqual(len(lines), 1)
        self.assertIn("全部失败", lines[0])
        self.assertIn("禁止", lines[0])


class PublishResultTests(unittest.TestCase):
    def test_publish_registers_a_schema_valid_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, gates = fixtures.tracked_project(Path(directory), _small_frame())
            document = fixtures.analysis_plan("inputs/IN-001/dataset.csv")
            fixtures.submit_and_confirm(
                project,
                plan_type="analysis",
                document=document,
                decision_id=gates["method"],
            )
            state, records = _configuration(project)
            before = len(state["artifacts"])
            publication = results.publish_result(
                state,
                command="analyze",
                plan=records["plan"],
                dataset=records["dataset"],
                report=_report(),
                document={
                    "execution_status": "succeeded",
                    "run_id": "RUN-000000000001",
                    "command": "analyze",
                },
            )
            record = publication["artifact"]
            self.assertEqual(record["kind"], "analysis_results")
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["id"], "AR-003")
            self.assertEqual(record["produced_by"]["plan_id"], records["plan"]["id"])
            self.assertEqual(record["inputs"], [
                {"ref": "IN-001", "sha256": records["dataset"]["sha256"]}
            ])
            self.assertEqual(record["provenance"]["track"], "real")
            self.assertEqual(record["provenance"]["origin"], "real")
            self.assertEqual(record["provenance"]["chain"], ["IN-001"])
            self.assertEqual(len(state["artifacts"]), before + 1)
            self.assertEqual(publication["relative_path"], record["path"])
            payload = json.loads(publication["content"].decode("utf-8"))
            self.assertEqual(payload["artifact_id"], record["id"])
            self.assertEqual(payload["artifact_path"], record["path"])
            self.assertIsNone(payload["supersedes"])
            save_state(project, state)
            reloaded = load_state(project)
            self.assertEqual(reloaded["artifacts"][-1]["id"], record["id"])

    def test_supersede_invalidates_downstream_reviews_and_release(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, gates = fixtures.tracked_project(Path(directory), _small_frame())
            document = fixtures.analysis_plan("inputs/IN-001/dataset.csv")
            fixtures.submit_and_confirm(
                project,
                plan_type="analysis",
                document=document,
                decision_id=gates["method"],
            )
            state, records = _configuration(project)
            first = results.publish_result(
                state,
                command="analyze",
                plan=records["plan"],
                dataset=records["dataset"],
                report=_report(),
                document={
                    "execution_status": "succeeded",
                    "run_id": "RUN-000000000001",
                    "command": "analyze",
                },
            )["artifact"]

            report_bytes = b"old downstream report\n"
            report_path = "artifacts/downstream-report.md"
            (project / report_path).write_bytes(report_bytes)
            downstream = registry.register_artifact(
                state,
                kind="analysis_report",
                relative_path=report_path,
                sha256=sha256_bytes(report_bytes),
                bytes_count=len(report_bytes),
                command="analyze",
                plan_id=records["plan"]["id"],
                inputs=[{"ref": "IN-001", "sha256": records["dataset"]["sha256"]}],
                depends_on=[first["id"]],
                provenance={"track": "real", "origin": "real", "chain": ["IN-001"]},
            )
            state["release"]["status"] = "verified"
            review = review_entry(
                "RV-001",
                artifacts=[{"ref": first["id"], "sha256": first["sha256"]}],
            )
            state["reviews"].append(review)

            second_publication = results.publish_result(
                state,
                command="analyze",
                plan=records["plan"],
                dataset=records["dataset"],
                report=_report(),
                document={
                    "execution_status": "partial",
                    "run_id": "RUN-000000000002",
                    "command": "analyze",
                },
            )
            second = second_publication["artifact"]
            self.assertEqual(second["status"], "partial")
            self.assertEqual(second["supersedes"], first["id"])
            self.assertEqual(state["artifacts"][2]["status"], "superseded")
            self.assertEqual(downstream["status"], "invalidated")
            self.assertEqual(downstream["invalidated_by"]["cause_ref"], second["id"])
            self.assertEqual(state["reviews"][0]["status"], "stale")
            self.assertEqual(state["release"]["status"], "in_progress")
            self.assertEqual(second_publication["stale_reviews"], ["RV-001"])
            self.assertEqual(
                [item["ref"] for item in second_publication["invalidated"]],
                [downstream["id"]],
            )
            save_state(project, state)
            reloaded = load_state(project)
            self.assertEqual(reloaded["artifacts"][2]["status"], "superseded")
            self.assertEqual(reloaded["reviews"][0]["status"], "stale")


if __name__ == "__main__":
    unittest.main()
