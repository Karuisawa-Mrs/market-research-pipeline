"""Integrity closure and event log tests (design section 3.6)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.engine.project import validate_project, write_event_log
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import make_project


class IntegrityClosureTests(unittest.TestCase):
    def test_missing_and_tampered_files_are_reported_without_repair(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            base_entry = {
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
            state["inputs"].append(dict(base_entry))
            save_state(project, state)
            report = validate_project(project)
            problems = report["integrity_problems"]
            self.assertEqual(len(problems), 1)
            self.assertEqual(problems[0]["problem"], "missing")
            self.assertFalse((project / "inputs" / "data.csv").exists())

    def test_tampered_plan_file_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            plan_path = project / "plans" / "PL-001-analysis-v1.json"
            plan_path.parent.mkdir(parents=True, exist_ok=True)
            plan_path.write_text('{"schema_version": "2.0"}', encoding="utf-8")
            state = load_state(project)
            state["plans"].append(
                {
                    "id": "PL-001",
                    "type": "analysis",
                    "version": 1,
                    "path": "plans/PL-001-analysis-v1.json",
                    "sha256": "0" * 64,
                    "status": "confirmed",
                    "decision_id": None,
                    "submitted_at": "2026-01-01T00:00:00+00:00",
                    "confirmed_at": "2026-01-01T00:00:00+00:00",
                    "supersedes": None,
                }
            )
            save_state(project, state)
            report = validate_project(project)
            problems = report["integrity_problems"]
            self.assertEqual(len(problems), 1)
            self.assertEqual(problems[0]["problem"], "tampered")
            self.assertEqual(problems[0]["kind"], "plan")
            self.assertIn("actual_sha256", problems[0])

    def test_validate_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            before = (project / "project.json").read_text(encoding="utf-8")
            validate_project(project)
            self.assertEqual((project / "project.json").read_text(encoding="utf-8"), before)


class EventLogTests(unittest.TestCase):
    def test_events_are_appended_with_a_monotonic_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            first = write_event_log(project, state, {"type": "plan_confirmed"})
            second = write_event_log(project, state, {"type": "artifact_created"})
            self.assertEqual(first, 1)
            self.assertEqual(second, 2)
            self.assertEqual(state["events"]["last_seq"], 2)
            lines = (
                (project / "logs" / "events.jsonl").read_text(encoding="utf-8").splitlines()
            )
            self.assertEqual(len(lines), 2)
            first_record = json.loads(lines[0])
            self.assertEqual(first_record["seq"], 1)
            self.assertEqual(first_record["type"], "plan_confirmed")
            self.assertTrue(first_record["at"])

    def test_event_log_path_follows_the_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["events"]["log"] = "logs/custom.jsonl"
            write_event_log(project, state, {"type": "custom"})
            self.assertTrue((project / "logs" / "custom.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
