"""Step 9 real LibreOffice → PDF → PyMuPDF acceptance and staleness tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.manifest import check_manifest_consistency
from mrp.engine.render import layout as layout_engine
from mrp.engine.render.manifest import layout_release_reasons
from mrp.engine.schemas import LAYOUT_REPORT_SCHEMA, MANIFEST_SCHEMA, validate_document
from mrp.engine.state import load_state
from tests.v2.helpers import parse_stdout, run_cli
from tests.v2.render.fixtures import RESEARCH_DESIGN_MARKDOWN, report_project, survey_project


def _manifest(project: Path) -> dict:
    document = json.loads((project / "deliverables" / "manifest.json").read_text(encoding="utf-8"))
    validate_document(document, MANIFEST_SCHEMA)
    return document


class RealPageAcceptanceTests(unittest.TestCase):
    def test_questionnaire_matrix_passes_real_page_level_layout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = survey_project(Path(directory))
            project = fixture["project"]
            rendered = commands.render_command(
                project, kind="questionnaire", input_value=fixture["questionnaire_plan_id"]
            )
            deliverable = rendered["deliverable"]
            revision_before = load_state(project)["revision"]
            checked = commands.layout_check_command(project, deliverable=deliverable["id"])
            self.assertTrue(checked["passed"])
            report = checked["layout_report_document"]
            validate_document(report, LAYOUT_REPORT_SCHEMA)
            artifact = checked["layout_report"]
            self.assertEqual(artifact["kind"], "layout_report")
            self.assertEqual(artifact["status"], "succeeded")
            self.assertEqual(artifact["depends_on"], [deliverable["id"]])
            self.assertEqual(report["target"]["ref"], deliverable["id"])
            self.assertEqual(report["target"]["path"], "deliverables/questionnaire.docx")
            self.assertEqual(report["target"]["sha256"], deliverable["sha256"])
            self.assertIn("LibreOffice", report["tools"]["libreoffice"])
            self.assertTrue(report["tools"]["pymupdf"])
            self.assertEqual(artifact["validation"]["target_sha256"], deliverable["sha256"])
            self.assertTrue(artifact["validation"]["passed"])
            self.assertGreaterEqual(len(report["pages"]), 1)
            self.assertTrue(all(not page["blank"] for page in report["pages"]))
            self.assertTrue(any(page["table_cells"] > 0 for page in report["pages"]))
            checks = {item["id"]: item for item in report["checks"]}
            self.assertTrue(all(item["ok"] for item in report["checks"]), [item for item in report["checks"] if not item["ok"]])
            self.assertTrue(checks["matrix_column_width"]["ok"])
            self.assertIn("7.0cm", checks["matrix_column_width"]["detail"])
            self.assertTrue(checks["table_borders_rendered"]["ok"])
            saved = json.loads((project / artifact["path"]).read_text(encoding="utf-8"))
            self.assertEqual(saved, report)
            state = load_state(project)
            self.assertEqual(state["revision"], revision_before + 1)
            manifest = _manifest(project)
            entry = next(item for item in manifest["layout_reports"] if item["ref"] == artifact["id"])
            self.assertTrue(entry["passed"])
            self.assertEqual(entry["target_ref"], deliverable["id"])
            self.assertEqual(entry["target_sha256"], deliverable["sha256"])
            self.assertEqual(layout_release_reasons(state), [])
            self.assertEqual(check_manifest_consistency(project, state), [])

    def test_rerendering_report_makes_previous_layout_report_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = report_project(Path(directory))
            project = fixture["project"]
            first = commands.render_command(project, kind="report", input_value=fixture["source_id"])
            first_docx = first["deliverable"]
            checked = commands.layout_check_command(project, deliverable=first_docx["id"])
            old_report_id = checked["layout_report"]["id"]
            self.assertEqual(len(_manifest(project)["layout_reports"]), 1)

            second = commands.render_command(project, kind="report", input_value=fixture["source_id"])
            second_docx = second["deliverable"]
            self.assertEqual(second["superseded"], [first_docx["id"]])
            self.assertNotEqual(second_docx["id"], first_docx["id"])
            state = load_state(project)
            artifacts = {item["id"]: item for item in state["artifacts"]}
            self.assertEqual(artifacts[first_docx["id"]]["status"], "superseded")
            old_report = artifacts[old_report_id]
            self.assertEqual(old_report["status"], "invalidated")
            self.assertEqual(old_report["invalidated_by"]["cause_ref"], second_docx["id"])
            self.assertTrue(old_report["validation"]["passed"])
            reasons = layout_release_reasons(state)
            self.assertEqual(len(reasons), 1)
            self.assertIn(second_docx["id"], reasons[0])
            self.assertEqual(_manifest(project)["layout_reports"], [])
            self.assertEqual(check_manifest_consistency(project, state), [])
            with self.assertRaises(MrpError) as stale:
                commands.layout_check_command(project, deliverable=first_docx["id"])
            self.assertEqual(stale.exception.code, ErrorCode.STATE_CONFLICT)
            self.assertEqual(stale.exception.exit_code, 3)

            recomposed = commands.report_compose_command(
                project, spec_file=fixture["spec"], narrative_file=fixture["narrative"]
            )
            retired_state = load_state(project)
            retired = {item["id"]: item for item in retired_state["artifacts"]}
            self.assertEqual(retired[second_docx["id"]]["status"], "invalidated")
            third = commands.render_command(
                project, kind="report", input_value=recomposed["report_source"]["id"]
            )
            third_docx = third["deliverable"]
            refreshed = load_state(project)
            self.assertEqual(refreshed["release"]["primary_deliverable_ids"], [third_docx["id"]])
            manifest = _manifest(project)
            self.assertEqual([item["ref"] for item in manifest["deliverables"]], [third_docx["id"]])
            self.assertEqual([item["ref"] for item in manifest["documents"]], [third_docx["id"]])
            self.assertEqual(manifest["layout_reports"], [])
            self.assertEqual(len(layout_release_reasons(refreshed)), 1)
            self.assertEqual(check_manifest_consistency(project, refreshed), [])

    def test_research_design_with_math_and_explicit_toc_passes_via_real_cli(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = survey_project(Path(directory))
            project = fixture["project"]
            source = project / "drafts" / "research-design.md"
            source.write_text(RESEARCH_DESIGN_MARKDOWN, encoding="utf-8", newline="\n")
            rendered = run_cli(
                "render", "--dir", str(project), "--kind", "research-design", "--input", str(source), "--toc"
            )
            self.assertEqual(rendered.returncode, 0, rendered.stdout + rendered.stderr)
            envelope = parse_stdout(rendered)
            self.assertTrue(envelope["ok"])
            self.assertEqual(envelope["command"], "render")
            deliverable = envelope["result"]["deliverable"]
            self.assertEqual(envelope["result"]["docx_validation"]["math_count"], 1)
            self.assertNotIn("Traceback", rendered.stderr)

            checked = run_cli("layout-check", "--dir", str(project), "--deliverable", deliverable["id"])
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            output = parse_stdout(checked)
            self.assertTrue(output["ok"])
            self.assertEqual(output["command"], "layout-check")
            result = output["result"]
            self.assertTrue(result["passed"])
            self.assertEqual(result["layout_report"]["kind"], "layout_report")
            checks = {item["id"]: item for item in result["checks"]}
            self.assertTrue(all(item["ok"] for item in checks.values()), [item for item in checks.values() if not item["ok"]])
            self.assertTrue(checks["no_empty_toc"]["ok"])
            self.assertIn("目录已生成", checks["no_empty_toc"]["detail"])
            self.assertTrue(checks["formula_rendered"]["ok"])
            self.assertIn("1 个原生 OMML", checks["formula_rendered"]["detail"])
            self.assertTrue(checks["table_borders_rendered"]["ok"])
            self.assertNotIn("Traceback", checked.stderr)
            self.assertTrue((project / result["layout_report"]["path"]).is_file())


class LayoutCommandFailureTests(unittest.TestCase):
    def test_missing_libreoffice_or_pymupdf_exits_6_with_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = survey_project(Path(directory))
            project = fixture["project"]
            rendered = commands.render_command(
                project, kind="questionnaire", input_value=fixture["questionnaire_plan_id"]
            )
            deliverable_id = rendered["deliverable"]["id"]
            before = (project / "project.json").read_bytes()
            with mock.patch.object(layout_engine, "find_soffice", return_value=None):
                with self.assertRaises(MrpError) as missing_lo:
                    commands.layout_check_command(project, deliverable=deliverable_id)
            self.assertEqual(missing_lo.exception.code, ErrorCode.DEPENDENCY_MISSING)
            self.assertEqual(missing_lo.exception.exit_code, 6)
            self.assertEqual(missing_lo.exception.details["dependency"], "libreoffice")
            self.assertEqual((project / "project.json").read_bytes(), before)

            with mock.patch.object(layout_engine, "find_pymupdf_module", return_value=None):
                with self.assertRaises(MrpError) as missing_pdf:
                    commands.layout_check_command(project, deliverable=deliverable_id)
            self.assertEqual(missing_pdf.exception.code, ErrorCode.DEPENDENCY_MISSING)
            self.assertEqual(missing_pdf.exception.exit_code, 6)
            self.assertEqual(missing_pdf.exception.details["dependency"], "pymupdf")
            self.assertEqual((project / "project.json").read_bytes(), before)
            state = load_state(project)
            self.assertFalse([item for item in state["artifacts"] if item["kind"] == "layout_report"])

    def test_failed_acceptance_exits_5_and_persists_failed_layout_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = survey_project(Path(directory))
            project = fixture["project"]
            rendered = commands.render_command(
                project, kind="sampling-fieldwork", input_value=fixture["sampling_plan_id"]
            )
            deliverable = rendered["deliverable"]
            fake_report = {
                "schema_version": "2.0",
                "generated_at": "2026-12-20T00:00:00+00:00",
                "target": {
                    "ref": deliverable["id"],
                    "path": deliverable["path"],
                    "sha256": deliverable["sha256"],
                },
                "tools": {"libreoffice": "LibreOffice fake", "pymupdf": "1.0"},
                "pages": [
                    {
                        "number": 1,
                        "width": 595.3,
                        "height": 841.9,
                        "blank": False,
                        "table_cells": 0,
                        "text_blocks": 3,
                    }
                ],
                "checks": [
                    {"id": "pages_rendered", "ok": True, "detail": "1 页"},
                    {"id": "matrix_column_width", "ok": False, "detail": "表1 首列 2.0cm 小于 6.5cm"},
                ],
                "passed": False,
            }
            before = load_state(project)["revision"]
            with mock.patch.object(layout_engine, "run_layout_check", return_value=fake_report):
                with self.assertRaises(MrpError) as failed:
                    commands.layout_check_command(project, deliverable=deliverable["id"])
            error = failed.exception
            self.assertEqual(error.code, ErrorCode.LAYOUT_CHECK_FAILED)
            self.assertEqual(error.exit_code, 5)
            self.assertIn("matrix_column_width", error.reason)
            self.assertTrue(error.fix)
            self.assertEqual(error.details["passed"], False)
            self.assertEqual(error.details["failed_checks"][0]["id"], "matrix_column_width")
            report_id = error.details["layout_report_id"]
            state = load_state(project)
            self.assertEqual(state["revision"], before + 1)
            record = next(item for item in state["artifacts"] if item["id"] == report_id)
            self.assertEqual(record["kind"], "layout_report")
            self.assertEqual(record["status"], "failed")
            self.assertFalse(record["validation"]["passed"])
            self.assertEqual(record["validation"]["failed_checks"], ["matrix_column_width"])
            self.assertEqual(record["depends_on"], [deliverable["id"]])
            self.assertTrue((project / record["path"]).is_file())
            manifest = _manifest(project)
            entry = next(item for item in manifest["layout_reports"] if item["ref"] == report_id)
            self.assertFalse(entry["passed"])
            self.assertEqual(entry["status"], "failed")
            self.assertTrue(layout_release_reasons(state))
            self.assertEqual(check_manifest_consistency(project, state), [])


if __name__ == "__main__":
    unittest.main()
