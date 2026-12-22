"""Regression: `track set` binds only to a confirmed, active decision of the data gate."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from tests.v2.helpers import parse_stdout, run_cli
from tests.v2.provenance import fixtures


class TrackDecisionGateTests(unittest.TestCase):
    def test_a_decision_from_another_gate_is_refused_with_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            purpose_id = fixtures.confirm_gate(project, "purpose")
            fixtures.confirm_gate(project, "design")
            data_id = fixtures.confirm_data_gate(project)
            before = (project / "project.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.track_set_command(
                    project,
                    slot="analysis",
                    dataset_input_id="IN-001",
                    decision_id=purpose_id,
                )
            error = raised.exception
            self.assertEqual(error.code, ErrorCode.GATE_NOT_CONFIRMED.value)
            self.assertEqual(error.exit_code, 3)
            self.assertEqual(error.object, purpose_id)
            self.assertEqual(error.details["expected_gate"], "data")
            self.assertEqual(error.details["actual_gate"], "purpose")
            self.assertTrue(error.fix)
            self.assertEqual((project / "project.json").read_bytes(), before)
            self.assertEqual(list((project / ".mrp" / "tx").iterdir()), [])
            state = fixtures.state_of(project)
            self.assertIsNone(state["tracks"]["analysis"])
            self.assertIsNone(state["tracks"]["rehearsal"])
            self.assertEqual(state["tracks"]["mode"], "undecided")
            self.assertIsNone(state["release"]["release_class"])
            # The correctly gated decision still works afterwards.
            accepted = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=data_id,
            )
            self.assertEqual(accepted["decision_id"], data_id)
            self.assertEqual(accepted["release_class_after"], "evidence")

    def test_every_other_gate_decision_is_refused_and_the_data_decision_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            decision_ids = {
                gate: fixtures.confirm_gate(project, gate)
                for gate in ("purpose", "design", "data", "method")
            }
            for gate in ("purpose", "design", "method"):
                with self.assertRaises(MrpError) as raised:
                    commands.track_set_command(
                        project,
                        slot="analysis",
                        dataset_input_id="IN-001",
                        decision_id=decision_ids[gate],
                    )
                self.assertEqual(raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value)
                self.assertEqual(raised.exception.details["actual_gate"], gate)
                self.assertIsNone(fixtures.state_of(project)["tracks"]["analysis"])
            self.assertEqual(
                [item["status"] for item in fixtures.state_of(project)["decisions"]],
                ["active", "active", "active", "active"],
            )
            accepted = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=decision_ids["data"],
            )
            self.assertEqual(accepted["decision_id"], decision_ids["data"])
            self.assertEqual(accepted["release_class_after"], "evidence")

    def test_a_superseded_data_decision_is_refused_in_favour_of_the_active_one(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            fixtures.confirm_gate(project, "purpose")
            fixtures.confirm_gate(project, "design")
            first = fixtures.confirm_data_gate(project)
            replacement = project / "drafts" / "data-replacement.json"
            replacement.write_text(
                json.dumps(
                    {
                        "topic": "数据轨更新",
                        "decision": "改用更新后的 data 决定",
                        "rationale": "测试替代记录",
                        "evidence_refs": [],
                        "supersedes": first,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            confirmed = commands.gate_confirm_command(
                project, gate="data", decision_file=replacement
            )
            active = confirmed["decision"]["id"]
            self.assertNotEqual(active, first)
            with self.assertRaises(MrpError) as raised:
                commands.track_set_command(
                    project,
                    slot="analysis",
                    dataset_input_id="IN-001",
                    decision_id=first,
                )
            self.assertEqual(raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value)
            self.assertIn("superseded", raised.exception.reason)
            self.assertIsNone(fixtures.state_of(project)["tracks"]["analysis"])
            result = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=active,
            )
            self.assertEqual(result["release_class_after"], "evidence")

    def test_cli_track_set_with_a_purpose_decision_exits_3_with_structured_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            purpose_id = fixtures.confirm_gate(project, "purpose")
            fixtures.confirm_gate(project, "design")
            fixtures.confirm_data_gate(project)
            before = (project / "project.json").read_bytes()
            completed = run_cli(
                "track",
                "set",
                "--dir",
                str(project),
                "--track",
                "analysis",
                "--dataset",
                "IN-001",
                "--decision",
                purpose_id,
            )
            self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            error = envelope["error"]
            self.assertEqual(error["code"], "GATE_NOT_CONFIRMED")
            self.assertEqual(error["object"], purpose_id)
            self.assertIn("data", error["reason"])
            self.assertTrue(error["fix"])
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)
            self.assertEqual((project / "project.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
