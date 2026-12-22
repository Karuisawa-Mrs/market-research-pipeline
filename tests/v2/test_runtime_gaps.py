"""Regression tests for release closure and fixture generation added in Step 11."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands, paths, review
from mrp.engine.state import load_state, save_state
from tests.v2.helpers import parse_stdout, run_cli


class FixtureCommandAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._temporary = tempfile.TemporaryDirectory(prefix="mrp-step11-fixtures-")
        cls.root = Path(cls._temporary.name)
        cls.generated: dict[str, dict] = {}
        for kind in ("survey", "forecast"):
            completed = run_cli("fixture", "--kind", kind, "--dir", str(cls.root / kind))
            if completed.returncode != 0:
                raise AssertionError(completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            cls.generated[kind] = envelope

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary.cleanup()

    def project(self, kind: str) -> Path:
        envelope = self.generated[kind]
        return Path(envelope["project"])

    def test_survey_fixture_is_finalized_rehearsal_with_four_checked_documents(self) -> None:
        envelope = self.generated["survey"]
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["command"], "fixture")
        result = envelope["result"]
        self.assertEqual(result["status"], "finalized")
        self.assertEqual(result["release_class"], "rehearsal")
        self.assertEqual(result["mode"], "full-survey")
        self.assertEqual(result["seed"], 20260710)
        self.assertEqual(result["execution_status"], "succeeded")
        self.assertEqual(result["tracks"]["track_mode"], "simulated_rehearsal")
        self.assertTrue(result["tracks"]["row_markers"]["row_marker_verified"])
        self.assertEqual(result["tracks"]["row_markers"]["rows"], 120)
        self.assertEqual(result["review"]["outcome"], "passed")
        project = self.project("survey")
        state = load_state(project)
        self.assertEqual(state["release"]["status"], "finalized")
        self.assertEqual(state["release"]["release_decision_id"], "D-007")
        self.assertIsNotNone(state["release"]["finalized_at"])
        self.assertFalse([item for item in state["artifacts"] if item["status"] != "succeeded"])
        docx = [item for item in state["artifacts"] if item["kind"].endswith("_docx")]
        self.assertEqual(
            {item["kind"] for item in docx},
            {"research_design_docx", "questionnaire_docx", "sampling_fieldwork_docx", "report_docx"},
        )
        self.assertEqual(state["release"]["primary_deliverable_ids"], [item["id"] for item in docx])
        for item in docx:
            self.assertTrue((project / item["path"]).is_file())
            with zipfile.ZipFile(project / item["path"]) as archive:
                self.assertIn("word/document.xml", archive.namelist())
            if item["kind"] == "report_docx":
                self.assertTrue(item["validation"]["rehearsal_marked"])
                self.assertEqual(item["path"], "deliverables/report-simulated.docx")
        reports = [item for item in state["artifacts"] if item["kind"] == "layout_report"]
        self.assertEqual(len(reports), 4)
        for item in docx:
            matching = [
                report
                for report in reports
                if report["validation"]["target_ref"] == item["id"]
                and report["validation"]["target_sha256"] == item["sha256"]
                and report["validation"]["passed"] is True
            ]
            self.assertEqual(len(matching), 1)
        validated = commands.validate_project(project)
        self.assertTrue(validated["ok"])
        self.assertEqual(validated["release_status"], "finalized")
        self.assertEqual(validated["integrity_problems"], [])
        self.assertEqual(validated["release_blockers"], [])

    def test_forecast_fixture_exercises_dynamic_exogenous_and_interval_tables(self) -> None:
        envelope = self.generated["forecast"]
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["command"], "fixture")
        result = envelope["result"]
        self.assertEqual(result["status"], "finalized")
        self.assertEqual(result["release_class"], "rehearsal")
        self.assertEqual(result["mode"], "forecast")
        self.assertEqual(result["seed"], 20260710)
        self.assertEqual(result["execution_status"], "succeeded")
        self.assertEqual(result["selected_model"], "sarima")
        comparison = {item["id"]: item for item in result["comparison"]}
        self.assertEqual(len(comparison), 10)
        self.assertEqual(comparison["judgment"]["status"], "not_backtested")
        for model_id in ("naive", "seasonal_naive", "drift", "ses", "holt", "holt_winters", "arima", "sarima", "dynamic"):
            self.assertEqual(comparison[model_id]["status"], "succeeded", model_id)
        self.assertIsNotNone(comparison["dynamic"]["mase"])
        project = self.project("forecast")
        state = load_state(project)
        forecasts = next(item for item in state["artifacts"] if item["kind"] == "forecast_results")
        payload = json.loads((project / forecasts["path"]).read_text(encoding="utf-8"))
        self.assertEqual(payload["execution_status"], "succeeded")
        self.assertEqual(payload["forecast_count"], 60)
        self.assertEqual(len(payload["forecast_rows"]), 60)
        selected_rows = [row for row in payload["forecast_rows"] if row["method_id"] == "sarima"]
        self.assertEqual(len(selected_rows), 6)
        self.assertTrue(all("lower_95" in row and "upper_95" in row for row in selected_rows))
        self.assertTrue(payload["future_exogenous"]["columns"])
        model_artifact = next(item for item in state["artifacts"] if item["kind"] == "report_model")
        report_model = json.loads((project / model_artifact["path"]).read_text(encoding="utf-8"))
        forecast_table = next(item for item in report_model["tables"] if item["id"].endswith(":forecast"))
        self.assertEqual(len(forecast_table["rows"]), 60)
        self.assertTrue(all(row[0] in comparison for row in forecast_table["rows"]))
        self.assertTrue(all(isinstance(row[1], str) and row[1] for row in forecast_table["rows"]))
        self.assertTrue(all(isinstance(row[2], (int, float)) for row in forecast_table["rows"]))
        interval_rows = [row for row in forecast_table["rows"] if row[0] != "judgment"]
        self.assertEqual(len(interval_rows), 54)
        for column in range(3, len(forecast_table["columns"])):
            self.assertTrue(all(isinstance(row[column], (int, float)) for row in interval_rows))
        self.assertTrue(all(row[0] == "judgment" for row in forecast_table["rows"] if row[3] is None))
        sarima_result = next(item for item in report_model["results"] if item["id"].endswith(":sarima"))
        self.assertEqual(sarima_result["sample"]["n"], 6)
        self.assertEqual(len(sarima_result["values"]["forecasts"]), 6)
        judgment_result = next(item for item in report_model["results"] if item["id"].endswith(":judgment"))
        self.assertEqual(judgment_result["sample"]["n"], 6)
        self.assertEqual(len(judgment_result["values"]["forecasts"]), 6)
        self.assertEqual(payload["input"]["origin"], "simulated")
        self.assertEqual(payload["track"]["release_class"], "rehearsal")
        self.assertFalse([item for item in state["artifacts"] if item["status"] != "succeeded"])
        report = next(item for item in state["artifacts"] if item["kind"] == "report_docx")
        self.assertEqual(report["path"], "deliverables/report-simulated.docx")
        self.assertTrue(report["validation"]["rehearsal_marked"])
        manifest = json.loads((project / "deliverables" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["release_status"], "finalized")
        self.assertEqual(manifest["release_class"], "rehearsal")
        self.assertEqual(manifest["reviews"][0]["outcome"], "passed")
        self.assertEqual(len(manifest["layout_reports"]), 1)
        self.assertTrue(manifest["layout_reports"][0]["passed"])
        audit = next(item for item in state["artifacts"] if item["kind"] == "simulation_audit")
        audit_doc = json.loads((project / audit["path"]).read_text(encoding="utf-8"))
        self.assertEqual(audit_doc["generator"], "mrp fixture --kind forecast")
        self.assertEqual(audit_doc["output_sha256"], state["inputs"][0]["sha256"])
        self.assertTrue(commands.validate_project(project)["ok"])

    def test_rejected_finalize_leaves_state_and_manifest_unchanged(self) -> None:
        source = self.project("forecast")
        with tempfile.TemporaryDirectory(prefix="mrp-finalize-reject-") as directory:
            project = Path(directory) / "copy"
            shutil.copytree(source, project)
            state = load_state(project)
            state["release"]["status"] = "review"
            state["release"]["release_decision_id"] = None
            state["release"]["finalized_at"] = None
            save_state(project, state)
            report = next(item for item in state["artifacts"] if item["kind"] == "report_docx")
            with (project / report["path"]).open("ab") as handle:
                handle.write(b"tamper")
            state_before = (project / "project.json").read_bytes()
            manifest_before = (project / "deliverables" / "manifest.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.finalize_command(project, decision_id="D-007")
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)
            self.assertEqual(raised.exception.exit_code, 5)
            self.assertEqual((project / "project.json").read_bytes(), state_before)
            self.assertEqual((project / "deliverables" / "manifest.json").read_bytes(), manifest_before)

    def test_fixture_refuses_nonempty_target_and_unknown_kind(self) -> None:
        target = self.root / "occupied"
        target.mkdir()
        (target / "keep.txt").write_text("user data", encoding="utf-8")
        with self.assertRaises(MrpError) as occupied:
            commands.fixture_command("forecast", target)
        self.assertEqual(occupied.exception.code, ErrorCode.STATE_CONFLICT.value)
        self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "user data")
        with self.assertRaises(MrpError) as unknown:
            commands.fixture_command("other", self.root / "other")
        self.assertEqual(unknown.exception.code, ErrorCode.INVALID_ARGUMENT.value)
        self.assertFalse((self.root / "other").exists())


class EngineIoContractTests(unittest.TestCase):
    def test_non_utf8_plan_and_review_inputs_raise_actionable_mrp_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-io-errors-") as directory:
            root = Path(directory)
            project = root / "project"
            commands.init_project(project, title="编码错误回归", mode="analyze")
            bad = root / "bad.json"
            bad.write_bytes(b"\xff\xfe\x00broken")
            with self.assertRaises(MrpError) as plan_error:
                commands.plan_submit_command(project, plan_type="analysis", plan_file=bad)
            self.assertEqual(plan_error.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            self.assertEqual(plan_error.exception.exit_code, 2)
            self.assertIn("UTF-8", plan_error.exception.reason)
            self.assertTrue(plan_error.exception.fix)
            self.assertNotIn("Traceback", str(plan_error.exception))
            with self.assertRaises(MrpError) as review_error:
                review.read_json_document(bad, label="评审发现文件")
            self.assertEqual(review_error.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            self.assertEqual(review_error.exception.exit_code, 2)
            self.assertIn("UTF-8", review_error.exception.reason)
            self.assertTrue(review_error.exception.fix)

    def test_permission_denied_on_atomic_writes_is_structured_and_leaves_no_temp_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-write-errors-") as directory:
            root = Path(directory)
            target = root / "result.json"
            with mock.patch.object(Path, "open", side_effect=PermissionError("denied")):
                with self.assertRaises(MrpError) as text_error:
                    paths.write_text_atomic(target, "hello")
                with self.assertRaises(MrpError) as bytes_error:
                    paths.write_bytes_atomic(target, b"hello")
            for raised in (text_error, bytes_error):
                self.assertEqual(raised.exception.code, ErrorCode.PERMISSION_DENIED.value)
                self.assertEqual(raised.exception.exit_code, 6)
                self.assertTrue(raised.exception.fix)
                self.assertEqual(raised.exception.object, str(target))
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob("*.tmp-*")), [])
            self.assertEqual(list(root.glob(".*.tmp-*")), [])

            project = root / "project"
            commands.init_project(project, title="权限错误回归", mode="analyze")
            state = load_state(project)
            before = (project / "project.json").read_bytes()
            with mock.patch.object(Path, "open", side_effect=PermissionError("denied")):
                with self.assertRaises(MrpError) as state_error:
                    save_state(project, state)
            self.assertEqual(state_error.exception.code, ErrorCode.PERMISSION_DENIED.value)
            self.assertEqual(state_error.exception.exit_code, 6)
            self.assertEqual((project / "project.json").read_bytes(), before)
            self.assertEqual(list((project / ".mrp").glob("*.tmp-*")), [])


if __name__ == "__main__":
    unittest.main()
