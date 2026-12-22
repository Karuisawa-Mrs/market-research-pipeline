"""Engine level tests for the Step 3 project commands.

The command behaviour lives in mrp.engine.commands so that the CLI layer stays
a thin adapter. These tests call the engine directly; the CLI wiring for these
commands is assembled in a later step, together with the other v2 commands.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.state import load_state
from tests.v2.engine_helpers import make_project


class InitCommandTests(unittest.TestCase):
    def test_init_creates_a_v2_project_with_the_full_directory_shape(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            result = commands.init_project(project, title="子进程项目", mode="analyze")
            self.assertEqual(result["schema_version"], "2.0")
            self.assertEqual(result["mode"], "analyze")
            self.assertEqual(result["revision"], 0)
            self.assertTrue((project / "project.json").is_file())
            for name in (
                "inputs",
                "drafts",
                "plans",
                "artifacts",
                "deliverables",
                "reviews",
                "logs",
            ):
                self.assertTrue((project / name).is_dir(), name)
            self.assertTrue((project / ".mrp" / "tx").is_dir())
            self.assertTrue(result["next_actions"])

    def test_init_on_an_existing_project_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            commands.init_project(project, title="重复")
            with self.assertRaises(MrpError) as raised:
                commands.init_project(project, title="重复")
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)
            self.assertEqual(raised.exception.exit_code, 3)
            self.assertTrue(raised.exception.fix)

    def test_init_on_a_legacy_project_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "legacy"
            project.mkdir()
            (project / "project-state.json").write_text(
                json.dumps({"schema_version": "1.1"}), encoding="utf-8"
            )
            with self.assertRaises(MrpError) as raised:
                commands.init_project(project, title="旧项目")
            self.assertEqual(
                raised.exception.code, ErrorCode.LEGACY_PROJECT_UNSUPPORTED.value
            )

    def test_init_on_a_non_empty_directory_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            (project / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                commands.init_project(project, title="非空目录")
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)
            self.assertTrue((project / "keep.txt").exists())

    def test_init_with_an_unknown_mode_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            with self.assertRaises(MrpError) as raised:
                commands.init_project(project, title="坏模式", mode="unknown-mode")
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            self.assertFalse((project / "project.json").exists())


class ResumeCommandTests(unittest.TestCase):
    def test_resume_returns_the_recovery_view(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            result = commands.resume_project(project)
            self.assertEqual(result["project"]["mode"], "analyze")
            self.assertEqual(result["release"]["status"], "draft")
            self.assertEqual(len(result["gates"]), 6)
            self.assertFalse(result["gates"]["purpose"]["confirmed"])
            self.assertIsNone(result["interview"]["pending_unknown"])
            self.assertEqual(result["pending_transactions"], [])
            self.assertTrue(result["next_actions"])

    def test_resume_on_a_missing_project_reports_file_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(MrpError) as raised:
                commands.resume_project(Path(directory) / "absent")
            self.assertEqual(raised.exception.code, ErrorCode.FILE_NOT_FOUND.value)

    def test_resume_lists_invalidated_artifacts_and_next_actions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["artifacts"].append(
                {
                    "id": "AR-001",
                    "kind": "analysis_results",
                    "path": "artifacts/result.json",
                    "sha256": "0" * 64,
                    "bytes": 1,
                    "status": "invalidated",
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
                    "invalidated_at": "2026-01-02T00:00:00+00:00",
                    "invalidated_by": {
                        "cause": "输入数据被替换",
                        "cause_ref": "IN-001",
                        "at": "2026-01-02T00:00:00+00:00",
                    },
                }
            )
            from mrp.engine.state import save_state

            save_state(project, state)
            result = commands.resume_project(project)
            self.assertEqual(len(result["invalidated_artifacts"]), 1)
            self.assertEqual(
                result["invalidated_artifacts"][0]["cause"], "输入数据被替换"
            )
            self.assertTrue(result["next_actions"])


class ValidateCommandTests(unittest.TestCase):
    def test_validate_reports_release_blockers_as_a_structured_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            with self.assertRaises(MrpError) as raised:
                commands.validate_project(project)
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)
            details = raised.exception.details
            self.assertEqual(details["release_status"], "draft")
            self.assertTrue(details["release_blockers"])

    def test_validate_detects_a_tampered_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            artifact = project / "artifacts" / "result.json"
            artifact.write_text("{}", encoding="utf-8")
            state = load_state(project)
            state["artifacts"].append(
                {
                    "id": "AR-001",
                    "kind": "analysis_results",
                    "path": "artifacts/result.json",
                    "sha256": "0" * 64,
                    "bytes": 2,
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
            )
            from mrp.engine.state import save_state

            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                commands.validate_project(project)
            problems = raised.exception.details["integrity_problems"]
            self.assertEqual(len(problems), 1)
            self.assertEqual(problems[0]["problem"], "tampered")
            self.assertEqual(problems[0]["ref"], "AR-001")

    def test_validate_reports_a_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["inputs"].append(
                {
                    "id": "IN-001",
                    "path": "inputs/data.csv",
                    "sha256": "0" * 64,
                    "bytes": 1,
                    "kind": "dataset",
                    "origin": "real",
                    "row_marker_verified": False,
                    "simulation_audit_id": None,
                    "registered_at": "2026-01-01T00:00:00+00:00",
                }
            )
            from mrp.engine.state import save_state

            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                commands.validate_project(project)
            problems = raised.exception.details["integrity_problems"]
            self.assertEqual(problems[0]["problem"], "missing")


if __name__ == "__main__":
    unittest.main()
