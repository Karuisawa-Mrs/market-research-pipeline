"""Engine tests for the analyze command (Step 6)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from tests.v2.execution import fixtures


def _small_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "x": list(range(1, 13)),
            "y": [2, 4, 5, 4, 6, 8, 9, 8, 10, 12, 13, 12],
        }
    )


def _describe() -> dict:
    return {
        "id": "describe",
        "type": "descriptive",
        "rationale": "描述样本的基本分布。",
        "variables": ["x", "y"],
    }


def _broken_correlation() -> dict:
    return {
        "id": "broken",
        "type": "correlation",
        "rationale": "故意引用不存在的列以验证失败隔离。",
        "x": "missing_a",
        "y": "missing_b",
    }


def _prepare(
    directory: str,
    *,
    frame: pd.DataFrame | None = None,
    methods: list[dict] | None = None,
    input_path: str | None = None,
) -> tuple[Path, str, dict]:
    data = _small_frame() if frame is None else frame
    project, entry, gates = fixtures.tracked_project(Path(directory), data)
    submitted = fixtures.submit_and_confirm(
        project,
        plan_type="analysis",
        document=fixtures.analysis_plan(input_path or entry["path"], methods),
        decision_id=gates["method"],
    )
    return project, submitted["plan"]["id"], gates


class AnalyzeSuccessTests(unittest.TestCase):
    def test_analyze_success_registers_plan_and_provenance_bound_result(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            before = fixtures.state_of(project)
            output = commands.analyze_command(project, plan_id=plan_id)
            self.assertEqual(output["execution_status"], "succeeded")
            record = output["artifact"]
            self.assertEqual(record["kind"], "analysis_results")
            self.assertEqual(record["status"], "succeeded")
            self.assertEqual(record["produced_by"]["command"], "analyze")
            self.assertEqual(record["produced_by"]["plan_id"], plan_id)
            self.assertEqual(record["inputs"][0]["ref"], "IN-001")
            self.assertEqual(record["provenance"]["track"], "real")
            self.assertEqual(record["provenance"]["origin"], "real")
            self.assertEqual(record["supersedes"], None)
            self.assertTrue((project / record["path"]).is_file())
            self.assertEqual(output["result_path"], record["path"])
            self.assertEqual(output["invalidated"], [])
            self.assertEqual(output["stale_reviews"], [])

            result = output["result"]
            self.assertEqual(result["execution_status"], "succeeded")
            self.assertEqual(result["failed_methods"], [])
            self.assertEqual(result["disclosures"], [])
            self.assertEqual(result["multiplicity_disclosure"], (
                "未做多重比较校正；本说明仅作披露，不改变 p 值。"
            ))
            self.assertIn("描述性", result["inference_scope"])
            self.assertEqual([item["method_id"] for item in result["methods"]], ["describe", "corr"])
            self.assertTrue(all(item["status"] == "succeeded" for item in result["methods"]))
            self.assertEqual(result["plan"]["sha256"], before["plans"][-1]["sha256"])
            self.assertEqual(result["input"]["sha256"], before["inputs"][0]["sha256"])
            self.assertEqual(result["track"]["release_class"], "evidence")

            after = fixtures.state_of(project)
            self.assertEqual(after["revision"], before["revision"] + 1)
            stored = fixtures.read_result(project, after, "analysis_results")
            self.assertEqual(stored["artifact_id"], record["id"])
            self.assertEqual(stored["execution_status"], "succeeded")

    def test_analyze_vif_known_answer_flows_through_the_engine(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rng = np.random.default_rng(9)
            n = 80
            z1 = rng.normal(size=n)
            noise = rng.normal(size=n)
            rho = 0.64138587
            offset = 6.28291132
            z2 = rho * z1 + np.sqrt(1 - rho**2) * noise
            frame = pd.DataFrame({"x1": offset + z1, "x2": offset + z2})
            frame["y"] = 3.0 + 1.5 * z1 + 0.8 * z2 + rng.normal(scale=0.5, size=n)
            methods = [
                {
                    "id": "reg",
                    "type": "linear_regression",
                    "rationale": "已知答案的 VIF 对照。",
                    "outcome": "y",
                    "predictors": ["x1", "x2"],
                }
            ]
            project, plan_id, _ = _prepare(directory, frame=frame, methods=methods)
            output = commands.analyze_command(project, plan_id=plan_id)
            diagnostics = output["result"]["methods"][0]["diagnostics"]
            self.assertAlmostEqual(diagnostics["vif"]["x1"], 1.6977, places=4)
            self.assertAlmostEqual(diagnostics["vif"]["x2"], 1.6977, places=4)
            self.assertLess(diagnostics["vif"]["x1"], 10.0)

    def test_rerun_supersedes_the_previous_result_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            first = commands.analyze_command(project, plan_id=plan_id)["artifact"]
            second = commands.analyze_command(project, plan_id=plan_id)["artifact"]
            state = fixtures.state_of(project)
            stored_first = next(item for item in state["artifacts"] if item["id"] == first["id"])
            self.assertEqual(stored_first["status"], "superseded")
            self.assertEqual(second["status"], "succeeded")
            self.assertEqual(second["supersedes"], first["id"])
            self.assertNotEqual(second["path"], first["path"])
            self.assertTrue((project / second["path"]).is_file())
            current_results = [
                item
                for item in state["artifacts"]
                if item["kind"] == "analysis_results"
                and item["status"] in ("succeeded", "partial")
            ]
            self.assertEqual([item["id"] for item in current_results], [second["id"]])


class AnalyzeOutcomeTests(unittest.TestCase):
    def test_partial_analysis_registers_partial_result_and_raises_exit_4(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(
                directory, methods=[_describe(), _broken_correlation()]
            )
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=plan_id)
            error = raised.exception
            self.assertEqual(error.code, "EXECUTION_PARTIAL")
            self.assertEqual(error.exit_code, 4)
            self.assertIn("broken", error.reason)

            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "analysis_results")
            self.assertEqual(record["status"], "partial")
            result = fixtures.read_result(project, state, "analysis_results")
            self.assertEqual(result["execution_status"], "partial")
            self.assertEqual(result["failed_methods"], ["broken"])
            self.assertEqual(result["methods"][0]["status"], "succeeded")
            self.assertEqual(result["methods"][1]["status"], "failed")
            self.assertEqual(result["methods"][1]["error"]["code"], "INVALID_ARGUMENT")
            self.assertEqual(result["failures"][0]["method_id"], "broken")
            self.assertTrue(any("broken" in line and "partial" in line for line in result["disclosures"]))
            self.assertTrue(result["warnings"])
            self.assertEqual(error.details["artifact_id"], record["id"])
            self.assertEqual(error.details["artifact_path"], record["path"])
            self.assertEqual(error.details["status"], "partial")
            self.assertEqual(error.details["failed_methods"], ["broken"])
            self.assertTrue(error.details["disclosures"])

    def test_all_methods_failed_registers_failed_result_and_raises_exit_4(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory, methods=[_broken_correlation()])
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=plan_id)
            error = raised.exception
            self.assertEqual(error.code, "ALL_METHODS_FAILED")
            self.assertEqual(error.exit_code, 4)

            state = fixtures.state_of(project)
            record = fixtures.latest_artifact(state, "analysis_results")
            self.assertEqual(record["status"], "failed")
            result = fixtures.read_result(project, state, "analysis_results")
            self.assertEqual(result["execution_status"], "failed")
            self.assertEqual(result["failed_methods"], ["broken"])
            self.assertEqual(result["methods"][0]["status"], "failed")
            self.assertTrue(result["methods"][0]["error"])
            self.assertTrue(any("全部失败" in line for line in result["disclosures"]))
            self.assertEqual(error.details["artifact_id"], record["id"])
            self.assertEqual(error.details["status"], "failed")


class AnalyzePreconditionTests(unittest.TestCase):
    def test_unconfirmed_plan_is_refused_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, entry, gates = fixtures.tracked_project(Path(directory), _small_frame())
            path = fixtures.write_json(
                project / "drafts" / "analysis-unconfirmed.json",
                fixtures.analysis_plan(entry["path"]),
            )
            submitted = commands.plan_submit_command(
                project, plan_type="analysis", plan_file=path
            )
            before_state = (project / "project.json").read_bytes()
            before_artifacts = len(fixtures.state_of(project)["artifacts"])
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=submitted["plan"]["id"])
            self.assertEqual(raised.exception.code, ErrorCode.PLAN_NOT_CONFIRMED.value)
            self.assertEqual(raised.exception.exit_code, 3)
            self.assertEqual((project / "project.json").read_bytes(), before_state)
            self.assertEqual(len(fixtures.state_of(project)["artifacts"]), before_artifacts)

    def test_tampered_plan_file_is_refused_as_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            state = fixtures.state_of(project)
            plan = next(item for item in state["plans"] if item["id"] == plan_id)
            (project / plan["path"]).write_text(
                (project / plan["path"]).read_text(encoding="utf-8") + " ",
                encoding="utf-8",
            )
            before_state = (project / "project.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=plan_id)
            self.assertEqual(raised.exception.code, ErrorCode.PLAN_STALE.value)
            self.assertEqual(raised.exception.exit_code, 3)
            self.assertEqual((project / "project.json").read_bytes(), before_state)

    def test_plan_input_must_be_the_registered_path_not_a_track_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, gates = _prepare(directory, input_path="inputs/IN-999/missing.csv")
            before_state = (project / "project.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=state_of_plan_id(project))
            self.assertEqual(raised.exception.code, ErrorCode.PROVENANCE_TRACK_CONFLICT.value)
            self.assertEqual(raised.exception.exit_code, 3)
            self.assertEqual((project / "project.json").read_bytes(), before_state)
            self.assertEqual(len(fixtures.state_of(project)["artifacts"]), 2)

    def test_input_not_on_the_current_analysis_track_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, gates = fixtures.tracked_project(Path(directory), _small_frame())
            other_source = Path(directory) / "other.csv"
            _small_frame().to_csv(other_source, index=False)
            other = commands.inspect_command(project, input_path=other_source, origin="real")
            submitted = fixtures.submit_and_confirm(
                project,
                plan_type="analysis",
                document=fixtures.analysis_plan(other["input"]["path"]),
                decision_id=gates["method"],
            )
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=submitted["plan"]["id"])
            self.assertEqual(raised.exception.code, ErrorCode.PROVENANCE_TRACK_CONFLICT.value)

    def test_an_open_blocking_unknown_makes_the_method_gate_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, plan_id, _ = _prepare(directory)
            commands.unknown_open_command(
                project,
                gate="method",
                question="方法前提是否成立？",
                why="该前提影响推断是否可用。",
                blocking=True,
            )
            with self.assertRaises(MrpError) as raised:
                commands.analyze_command(project, plan_id=plan_id)
            self.assertEqual(raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value)
            self.assertEqual(raised.exception.exit_code, 3)


def state_of_plan_id(project: Path) -> str:
    state = fixtures.state_of(project)
    return next(item["id"] for item in state["plans"] if item["type"] == "analysis")


if __name__ == "__main__":
    unittest.main()
