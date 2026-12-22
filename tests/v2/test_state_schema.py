"""State Schema 2.0 tests: structure, validation and legacy rejection."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine.schemas import (
    LAYOUT_REPORT_SCHEMA,
    MANIFEST_SCHEMA,
    PLAN_SCHEMAS,
    REPORT_MODEL_SCHEMA,
    REVIEW_SCHEMA,
    REVISION_SCHEMA,
    STATE_SCHEMA,
    load_schema,
    validate_document,
)
from mrp.engine.state import empty_state, load_state, save_state
from tests.v2.engine_helpers import make_project, read_state


class SchemaDocumentTests(unittest.TestCase):
    def test_every_schema_document_is_a_valid_json_schema(self) -> None:
        from jsonschema import Draft202012Validator

        names = [
            STATE_SCHEMA,
            REVIEW_SCHEMA,
            REVISION_SCHEMA,
            MANIFEST_SCHEMA,
            REPORT_MODEL_SCHEMA,
            LAYOUT_REPORT_SCHEMA,
            *PLAN_SCHEMAS.values(),
        ]
        self.assertEqual(len(names), 12)
        for name in names:
            schema = load_schema(name)
            Draft202012Validator.check_schema(schema)
            self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")

    def test_state_schema_rejects_unknown_top_level_field(self) -> None:
        state = empty_state("测试")
        state["unexpected"] = True
        with self.assertRaises(MrpError) as raised:
            validate_document(state, STATE_SCHEMA)
        self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)

    def test_state_schema_requires_the_full_skeleton(self) -> None:
        state = empty_state("测试")
        del state["decisions"]
        with self.assertRaises(MrpError):
            validate_document(state, STATE_SCHEMA)

    def test_state_schema_rejects_a_wrong_schema_version(self) -> None:
        state = empty_state("测试")
        state["schema_version"] = "1.1"
        with self.assertRaises(MrpError):
            validate_document(state, STATE_SCHEMA)

    def test_state_schema_enforces_the_artifact_status_vocabulary(self) -> None:
        state = empty_state("测试")
        state["artifacts"].append(
            {
                "id": "AR-001",
                "kind": "analysis_results",
                "path": "artifacts/r.json",
                "sha256": "a" * 64,
                "bytes": 1,
                "status": "unknown-status",
                "produced_by": {
                    "command": "analyze",
                    "run_id": "RUN-abcdef123456",
                    "app_version": "2.0.0-dev",
                    "plan_id": None,
                },
                "inputs": [],
                "depends_on": [],
                "provenance": {"track": "none", "origin": None, "chain": []},
                "supersedes": None,
                "created_at": "2026-01-01T00:00:00+00:00",
                "invalidated_at": None,
                "invalidated_by": None,
            }
        )
        with self.assertRaises(MrpError):
            validate_document(state, STATE_SCHEMA)


class StateLoadingTests(unittest.TestCase):
    def test_empty_state_matches_the_schema_and_round_trips(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            self.assertEqual(state["schema_version"], "2.0")
            self.assertEqual(state["revision"], 0)
            self.assertEqual(state["release"]["status"], "draft")
            self.assertEqual(state["tracks"]["mode"], "undecided")
            self.assertEqual(state["mode_history"][0]["to"], state["mode"])
            self.assertEqual(read_state(project)["project_id"], state["project_id"])

    def test_legacy_state_is_rejected_with_a_structured_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            (project / "project-state.json").write_text(
                json.dumps({"schema_version": "1.1"}), encoding="utf-8"
            )
            with self.assertRaises(MrpError) as raised:
                load_state(project)
            self.assertEqual(
                raised.exception.code, ErrorCode.LEGACY_PROJECT_UNSUPPORTED.value
            )
            self.assertEqual(raised.exception.exit_code, 3)
            self.assertTrue(raised.exception.fix)

    def test_corrupt_state_file_reports_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "project.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                load_state(project)
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_JSON.value)
            self.assertEqual(raised.exception.exit_code, 2)

    def test_missing_state_file_reports_file_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            with self.assertRaises(MrpError) as raised:
                load_state(project)
            self.assertEqual(raised.exception.code, ErrorCode.FILE_NOT_FOUND.value)

    def test_duplicate_artifact_ids_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = read_state(project)
            entry = {
                "id": "AR-001",
                "kind": "analysis_results",
                "path": "artifacts/a.json",
                "sha256": "a" * 64,
                "bytes": 1,
                "status": "succeeded",
                "produced_by": {
                    "command": "analyze",
                    "run_id": "RUN-abcdef123456",
                    "app_version": "2.0.0-dev",
                    "plan_id": None,
                },
                "inputs": [],
                "depends_on": [],
                "provenance": {"track": "none", "origin": None, "chain": []},
                "supersedes": None,
                "created_at": "2026-01-01T00:00:00+00:00",
                "invalidated_at": None,
                "invalidated_by": None,
            }
            state["artifacts"].append(dict(entry))
            state["artifacts"].append(dict(entry))
            with self.assertRaises(MrpError) as raised:
                save_state(project, state)
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)

    def test_artifact_depending_on_a_missing_artifact_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = read_state(project)
            state["artifacts"].append(
                {
                    "id": "AR-002",
                    "kind": "report_markdown",
                    "path": "artifacts/report.md",
                    "sha256": "a" * 64,
                    "bytes": 1,
                    "status": "succeeded",
                    "produced_by": {
                        "command": "compose",
                        "run_id": "RUN-abcdef123456",
                        "app_version": "2.0.0-dev",
                        "plan_id": None,
                    },
                    "inputs": [],
                    "depends_on": ["AR-404"],
                    "provenance": {"track": "none", "origin": None, "chain": []},
                    "supersedes": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "invalidated_at": None,
                    "invalidated_by": None,
                }
            )
            with self.assertRaises(MrpError) as raised:
                save_state(project, state)
            self.assertIn("AR-404", raised.exception.reason)


if __name__ == "__main__":
    unittest.main()
