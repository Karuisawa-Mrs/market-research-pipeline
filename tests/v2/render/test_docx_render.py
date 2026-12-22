"""Step 9 DOCX rendering, layout repair and manifest tests (no LibreOffice)."""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from docx import Document
from docx.oxml.ns import qn

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.render import docx as docx_engine
from mrp.engine.render.layout import inspect_docx_structure
from mrp.engine.schemas import MANIFEST_SCHEMA, validate_document
from mrp.engine.state import load_state
from mrp.resources import resource_as_file
from tests.v2.engine_helpers import make_project
from tests.v2.provenance import fixtures as provenance_fixtures
from tests.v2.render.fixtures import RESEARCH_DESIGN_MARKDOWN, report_project, survey_project

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class ReferenceTemplateTests(unittest.TestCase):
    def test_all_four_reference_templates_define_table_and_grid_styles(self) -> None:
        for name in (
            "reference.docx",
            "reference-academic.docx",
            "reference-professional.docx",
            "reference-questionnaire.docx",
        ):
            with self.subTest(template=name):
                with resource_as_file(f"assets/{name}") as path:
                    self.assertGreater(path.stat().st_size, 1024)
                    document = Document(str(path))
                    for style_name in ("Table", "Table Grid"):
                        style = document.styles[style_name]
                        tbl_pr = style.element.find(qn("w:tblPr"))
                        self.assertIsNotNone(tbl_pr)
                        borders = tbl_pr.find(qn("w:tblBorders"))
                        self.assertIsNotNone(borders)
                        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
                            element = borders.find(qn("w:" + edge))
                            self.assertIsNotNone(element, (name, style_name, edge))
                            self.assertEqual(element.get(qn("w:val")), "single")
                    for heading in ("Title", "Heading 1", "Heading 2", "Heading 3"):
                        paragraph_format = document.styles[heading].paragraph_format
                        self.assertTrue(paragraph_format.keep_with_next, heading)
                        self.assertTrue(paragraph_format.keep_together, heading)
                        self.assertTrue(paragraph_format.widow_control, heading)
                    self.assertTrue(document.styles["Normal"].paragraph_format.widow_control)

    def test_reference_docx_file_handles_profiles_and_structured_errors(self) -> None:
        for profile, expected in (
            ("questionnaire", "reference-questionnaire.docx"),
            ("academic", "reference-academic.docx"),
            ("professional", "reference-professional.docx"),
        ):
            with self.subTest(profile=profile):
                with docx_engine.reference_docx_file(profile) as path:
                    self.assertEqual(path.name, expected)
                    self.assertTrue(path.is_file())
        with self.assertRaises(MrpError) as invalid:
            with docx_engine.reference_docx_file("executive"):
                pass
        self.assertEqual(invalid.exception.code, ErrorCode.INVALID_ARGUMENT)
        with self.assertRaises(MrpError) as raised:
            with resource_as_file("../report/compose.py"):
                pass
        self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN)
        with self.assertRaises(MrpError) as missing:
            with resource_as_file("assets/absent.docx"):
                pass
        self.assertEqual(missing.exception.code, ErrorCode.RESOURCE_MISSING)
        self.assertEqual(missing.exception.exit_code, 6)


class MarkdownRenderingTests(unittest.TestCase):
    def test_research_design_gets_native_omml_bordered_table_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", title="研究设计测试", mode="full-survey")
            source = Path(directory) / "research-design.md"
            source.write_text(RESEARCH_DESIGN_MARKDOWN, encoding="utf-8", newline="\n")
            result = commands.render_command(project, kind="research-design", input_value=str(source))
            deliverable = result["deliverable"]
            self.assertEqual(deliverable["kind"], "research_design_docx")
            self.assertEqual(deliverable["path"], "deliverables/research-design.docx")
            validation = result["docx_validation"]
            self.assertEqual(validation["math_count"], 1)
            self.assertEqual(validation["math_count_expected"], 1)
            self.assertEqual(validation["table_count"], 1)
            self.assertFalse(validation["toc_field"])
            self.assertEqual([item["kind"] for item in result["registered_artifacts"]], ["research_design_source", "research_design_docx"])
            self.assertIn(result["registered_artifacts"][0]["id"], deliverable["depends_on"])

            path = project / deliverable["path"]
            with zipfile.ZipFile(path) as archive:
                document_xml = archive.read("word/document.xml")
            from xml.etree import ElementTree as ET

            root = ET.fromstring(document_xml)
            self.assertEqual(len(root.findall(f".//{{{MATH_NS}}}oMath")), 1)
            info = inspect_docx_structure(path)
            self.assertEqual(info["table_count"], 1)
            table = info["tables"][0]
            self.assertEqual(table["style_id"], "Table")
            self.assertTrue(table["style_exists"])
            self.assertTrue(table["borders_visible"])
            self.assertTrue(table["widths_consistent"])
            self.assertTrue(all(width > 0 for width in table["grid_twips"]))
            self.assertEqual(
                [item["text"] for item in info["headings"]][:3],
                ["香料市场调研研究设计", "研究背景", "研究方法"],
            )

            manifest = json.loads((project / "deliverables" / "manifest.json").read_text(encoding="utf-8"))
            validate_document(manifest, MANIFEST_SCHEMA)
            self.assertEqual(result["manifest_artifact"]["kind"], "artifact_manifest")
            self.assertIn(deliverable["id"], [item["ref"] for item in manifest["documents"]])
            document_entry = next(item for item in manifest["documents"] if item["ref"] == deliverable["id"])
            self.assertEqual(document_entry["validation"]["math_count"], 1)
            self.assertIn("pandoc", manifest["software"])
            state = load_state(project)
            self.assertEqual(state["release"]["manifest_artifact_id"], result["manifest_artifact"]["id"])
            self.assertIn(deliverable["id"], state["release"]["primary_deliverable_ids"])
            self.assertEqual(state["revision"], 1)

    def test_raw_tex_and_undefined_macro_are_rejected_with_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", mode="analyze")
            before = (project / "project.json").read_bytes()
            source = Path(directory) / "bad.md"
            source.write_text("# 原始 TeX\n\n~~~{=latex}\n\\newpage\n~~~\n", encoding="utf-8", newline="\n")
            with self.assertRaises(MrpError) as raw:
                commands.render_command(project, kind="research-design", input_value=str(source))
            self.assertEqual(raw.exception.code, ErrorCode.RENDER_VALIDATION_FAILED)
            self.assertEqual(raw.exception.exit_code, 4)
            self.assertIn("原始 TeX", raw.exception.reason)
            self.assertEqual((project / "project.json").read_bytes(), before)

            source.write_text("# 未定义宏\n\n正文 $\\undefined{x}$。\n", encoding="utf-8", newline="\n")
            with self.assertRaises(MrpError) as macro:
                commands.render_command(project, kind="research-design", input_value=str(source))
            self.assertEqual(macro.exception.code, ErrorCode.RENDER_VALIDATION_FAILED)
            self.assertEqual(macro.exception.exit_code, 4)
            self.assertIn("Pandoc 生成 DOCX 失败", macro.exception.reason)
            self.assertIn("公式源位置", macro.exception.reason)
            self.assertGreaterEqual(macro.exception.details["math_locations"][0]["line"], 3)
            self.assertEqual((project / "project.json").read_bytes(), before)
            self.assertFalse((project / "deliverables" / "research-design.docx").exists())
            self.assertEqual(list((project / "artifacts").glob("*")), [])

    def test_missing_pandoc_exits_6_with_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", mode="analyze")
            source = Path(directory) / "design.md"
            source.write_text("# 标题\n\n正文。\n", encoding="utf-8", newline="\n")
            before = (project / "project.json").read_bytes()
            with mock.patch("mrp.engine.render.pandoc.find_pandoc", return_value=None):
                with self.assertRaises(MrpError) as raised:
                    commands.render_command(project, kind="research-design", input_value=str(source))
            self.assertEqual(raised.exception.code, ErrorCode.DEPENDENCY_MISSING)
            self.assertEqual(raised.exception.exit_code, 6)
            self.assertEqual(raised.exception.details["dependency"], "pandoc")
            self.assertTrue(raised.exception.fix)
            self.assertEqual((project / "project.json").read_bytes(), before)
            self.assertFalse((project / "deliverables" / "manifest.json").exists())

    def test_local_image_is_embedded_and_paths_outside_project_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project", mode="analyze")
            drafts = project / "drafts"
            drafts.mkdir(exist_ok=True)
            (drafts / "chart.png").write_bytes(PNG_1X1)
            source = drafts / "design-with-image.md"
            source.write_text("# 图文研究设计\n\n## 研究框架\n\n![研究框架示意](chart.png)\n", encoding="utf-8", newline="\n")
            result = commands.render_command(project, kind="research-design", input_value=str(source))
            self.assertEqual(result["docx_validation"]["image_count_expected"], 1)
            self.assertGreaterEqual(result["docx_validation"]["media_count"], 1)
            with zipfile.ZipFile(project / result["deliverable"]["path"]) as archive:
                self.assertTrue(any(name.startswith("word/media/") for name in archive.namelist()))

            outside = Path(directory) / "outside.png"
            outside.write_bytes(PNG_1X1)
            bad = drafts / "design-outside.md"
            bad.write_text(f"# 越界图片\n\n![越界图片]({outside.as_posix()})\n", encoding="utf-8", newline="\n")
            revision = load_state(project)["revision"]
            with self.assertRaises(MrpError) as raised:
                commands.render_command(project, kind="research-design", input_value=str(bad))
            self.assertEqual(raised.exception.code, ErrorCode.RENDER_VALIDATION_FAILED)
            self.assertEqual(raised.exception.exit_code, 4)
            self.assertIn("超出项目目录与文档源目录", raised.exception.reason)
            self.assertEqual(load_state(project)["revision"], revision)

    def test_sampling_plan_and_explicit_toc_render_from_confirmed_plans(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = survey_project(Path(directory))
            project = fixture["project"]
            sampling = commands.render_command(
                project, kind="sampling-fieldwork", input_value=fixture["sampling_plan_id"]
            )
            self.assertEqual(sampling["deliverable"]["kind"], "sampling_fieldwork_docx")
            self.assertEqual(sampling["deliverable"]["path"], "deliverables/sampling-fieldwork-plan.docx")
            self.assertEqual(sampling["deliverable"]["produced_by"]["plan_id"], fixture["sampling_plan_id"])
            self.assertGreaterEqual(sampling["docx_validation"]["table_count"], 1)
            self.assertIn("sampling_fieldwork_source", [item["kind"] for item in sampling["registered_artifacts"]])

            source = project / "drafts" / "research-design.md"
            source.write_text(RESEARCH_DESIGN_MARKDOWN, encoding="utf-8", newline="\n")
            design = commands.render_command(
                project, kind="research-design", input_value=str(source), toc=True
            )
            self.assertTrue(design["toc_requested"])
            self.assertTrue(design["docx_validation"]["toc_requested"])
            self.assertFalse(design["docx_validation"]["toc_field"])
            document = Document(str(project / design["deliverable"]["path"]))
            paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs]
            self.assertIn("目录", paragraphs)
            self.assertGreater(paragraphs.index("目录"), paragraphs.index("香料市场调研研究设计"))
            self.assertLess(paragraphs.index("目录"), paragraphs.index("研究背景"))
            state = load_state(project)
            primary = state["release"]["primary_deliverable_ids"]
            self.assertIn(sampling["deliverable"]["id"], primary)
            self.assertIn(design["deliverable"]["id"], primary)
            manifest = json.loads((project / "deliverables" / "manifest.json").read_text(encoding="utf-8"))
            refs = {item["ref"] for item in manifest["documents"]}
            self.assertTrue({sampling["deliverable"]["id"], design["deliverable"]["id"]} <= refs)


class QuestionnaireRenderingTests(unittest.TestCase):
    def test_questionnaire_matrix_geometry_keep_with_next_and_dictionary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = survey_project(Path(directory))
            project = fixture["project"]
            result = commands.render_command(
                project, kind="questionnaire", input_value=fixture["questionnaire_plan_id"]
            )
            deliverable = result["deliverable"]
            self.assertEqual(deliverable["kind"], "questionnaire_docx")
            self.assertEqual(deliverable["path"], "deliverables/questionnaire.docx")
            self.assertEqual(deliverable["produced_by"]["plan_id"], fixture["questionnaire_plan_id"])
            self.assertEqual(result["docx_validation"]["renderer"], "python-docx")
            self.assertEqual(result["docx_validation"]["item_count"], 5)
            kinds = [item["kind"] for item in result["registered_artifacts"]]
            self.assertEqual(kinds, ["questionnaire_data_dictionary", "questionnaire_docx"])
            dictionary = result["registered_artifacts"][0]
            csv_text = (project / dictionary["path"]).read_text(encoding="utf-8")
            self.assertIn("price_importance", csv_text)
            self.assertIn("usage_mean", csv_text)

            path = project / deliverable["path"]
            info = inspect_docx_structure(path)
            self.assertEqual(info["table_count"], 3)
            matrix = next(table for table in info["tables"] if table["first_cell"].strip() == "项目")
            expected_first = int(round(7.0 * 1440 / 2.54))
            self.assertEqual(matrix["grid_twips"][0], expected_first)
            self.assertAlmostEqual(matrix["grid_cm"][0], 7.0, places=2)
            self.assertGreaterEqual(matrix["grid_cm"][0], 6.5)
            others = matrix["grid_twips"][1:]
            self.assertEqual(len(others), 5)
            self.assertLessEqual(max(others) - min(others), 3)
            self.assertTrue(matrix["widths_consistent"])
            self.assertTrue(matrix["borders_visible"])

            document = Document(str(path))
            question = next(
                paragraph
                for paragraph in document.paragraphs
                if paragraph.text.startswith("4. 请评价下列因素")
            )
            self.assertEqual(question.style.name, "Question")
            self.assertTrue(question.paragraph_format.keep_with_next)
            matrix_table = next(table for table in document.tables if table.rows[0].cells[0].text.strip() == "项目")
            self.assertIsNotNone(matrix_table.rows[0]._tr.trPr.find(qn("w:tblHeader")))
            for row in matrix_table.rows:
                cannot_split = row._tr.trPr.find(qn("w:cantSplit"))
                self.assertIsNotNone(cannot_split)
                self.assertEqual(cannot_split.get(qn("w:val")), "true")
            # The 5-point likert options are a bordered, non-splitting one-row table.
            likert = next(table for table in document.tables if len(table.columns) == 5)
            self.assertEqual(likert.style.name, "Table Grid")
            self.assertIsNotNone(likert.rows[0]._tr.trPr.find(qn("w:cantSplit")))

    def test_questionnaire_semantic_validator_runs_before_rendering(self) -> None:
        invalid = provenance_fixtures.questionnaire_plan()
        invalid["sections"][0]["items"][0].pop("options")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "questionnaire.docx"
            with self.assertRaises(MrpError) as raised:
                with docx_engine.reference_docx_file("questionnaire") as template:
                    docx_engine.render_questionnaire_docx(invalid, template, output)
            self.assertEqual(raised.exception.code, ErrorCode.QUESTIONNAIRE_INVALID)
            self.assertEqual(raised.exception.exit_code, 2)
            self.assertFalse(output.exists())


class ReportRenderingTests(unittest.TestCase):
    def test_report_requires_registered_binding_and_rechecks_on_render(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = report_project(Path(directory))
            project = fixture["project"]
            with self.assertRaises(MrpError) as raw:
                commands.render_command(project, kind="report", input_value=str(fixture["narrative"]))
            self.assertEqual(raw.exception.code, ErrorCode.STATE_CONFLICT)
            self.assertEqual(raw.exception.exit_code, 3)
            with self.assertRaises(MrpError) as mismatch:
                commands.render_command(
                    project, kind="report", input_value=fixture["source_id"], profile="professional"
                )
            self.assertEqual(mismatch.exception.code, ErrorCode.INVALID_ARGUMENT)
            self.assertEqual(mismatch.exception.exit_code, 2)

            result = commands.render_command(project, kind="report", input_value=fixture["source_id"])
            deliverable = result["deliverable"]
            self.assertEqual(deliverable["kind"], "report_docx")
            self.assertEqual(deliverable["path"], "deliverables/report.docx")
            self.assertFalse(result["rehearsal"])
            self.assertEqual(deliverable["provenance"]["origin"], "real")
            self.assertTrue({fixture["model_id"], fixture["source_id"]} <= set(deliverable["depends_on"]))
            self.assertEqual(result["docx_validation"]["report_model_id"], fixture["model_id"])
            self.assertGreaterEqual(result["docx_validation"]["table_count"], 4)
            self.assertEqual(len(result["registered_artifacts"]), 1)

            source = next(
                item
                for item in load_state(project)["artifacts"]
                if item["id"] == fixture["source_id"]
            )
            target = project / source["path"]
            target.write_text(target.read_text(encoding="utf-8") + "\n人工改动\n", encoding="utf-8")
            with self.assertRaises(MrpError) as tampered:
                commands.render_command(project, kind="report", input_value=fixture["source_id"])
            self.assertEqual(tampered.exception.code, ErrorCode.HASH_MISMATCH)
            self.assertEqual(tampered.exception.exit_code, 3)

    def test_simulated_report_is_marked_in_header_body_and_core_properties(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fixture = report_project(Path(directory), simulated=True)
            project = fixture["project"]
            result = commands.render_command(project, kind="report", input_value=fixture["source_id"])
            self.assertTrue(result["rehearsal"])
            self.assertEqual(result["deliverable"]["path"], "deliverables/report-simulated.docx")
            self.assertTrue(result["docx_validation"]["rehearsal_marked"])
            self.assertFalse((project / "deliverables" / "report.docx").exists())
            document = Document(str(project / result["deliverable"]["path"]))
            for section in document.sections:
                self.assertIn(docx_engine.SIMULATION_MARKER, section.header.paragraphs[0].text)
            self.assertIn(docx_engine.SIMULATION_MARKER, document.paragraphs[0].text)
            self.assertIn("不代表真实调查结果", document.paragraphs[0].text)
            self.assertEqual(
                document.core_properties.subject, "Simulated-data pipeline rehearsal"
            )
            self.assertIn("simulated data", document.core_properties.keywords)
            self.assertGreaterEqual(result["docx_validation"]["math_count"], 0)
            manifest = json.loads((project / "deliverables" / "manifest.json").read_text(encoding="utf-8"))
            entry = next(item for item in manifest["documents"] if item["ref"] == result["deliverable"]["id"])
            self.assertTrue(entry["validation"]["rehearsal_marked"])
            self.assertEqual(entry["kind"], "report_docx")
            self.assertEqual(manifest["release_class"], "rehearsal")
            self.assertEqual(manifest["layout_reports"], [])


if __name__ == "__main__":
    unittest.main()
