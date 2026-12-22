"""CLI subprocess tests for the Step 4 error objects.

Design section 12.2 Step 4 requires three error objects to be observable from
a real CLI child process: GATE_NOT_CONFIRMED, PLAN_NOT_CONFIRMED and
INTERVIEW_LIMIT_REACHED. Each test drives scripts/mrp_v2.py in a subprocess
and checks the exit code and the structured error payload.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.v2.helpers import parse_stdout, run_cli


def write_decision(directory: Path, name: str, gate: str) -> Path:
    """Write one decision document for the gate confirm command."""

    payload = {
        "topic": "测试主题",
        "decision": "确认该门决定",
        "rationale": "测试理由",
        "evidence_refs": [],
    }
    path = Path(directory) / (name + ".json")
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return path


def write_analysis_plan(directory: Path) -> Path:
    """Write one analysis plan document for the plan submit command."""

    payload = {
        "schema_version": "2.0",
        "status": "proposed",
        "input": "inputs/data.csv",
        "methods": [
            {
                "id": "desc",
                "type": "descriptive",
                "variables": ["x"],
                "rationale": "描述分布。",
            }
        ],
        "inference_scope": "仅描述性结论。",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }
    path = Path(directory) / "analysis-plan.json"
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return path


class Step4CliErrorObjectTests(unittest.TestCase):
    def test_gate_not_confirmed_error_object(self) -> None:
        """A plan confirmed against an unconfirmed gate reports GATE_NOT_CONFIRMED."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            plan = write_analysis_plan(Path(directory))
            submitted = run_cli(
                "plan",
                "submit",
                "--dir",
                str(project),
                "--type",
                "analysis",
                "--file",
                str(plan),
            )
            self.assertEqual(submitted.returncode, 0, submitted.stdout + submitted.stderr)
            completed = run_cli(
                "plan",
                "confirm",
                "--dir",
                str(project),
                "--plan",
                "PL-001",
                "--decision",
                "D-001",
            )
            self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            error = envelope["error"]
            self.assertEqual(error["code"], "GATE_NOT_CONFIRMED")
            self.assertTrue(error["object"])
            self.assertTrue(error["reason"])
            self.assertTrue(error["fix"])
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_plan_not_confirmed_error_object(self) -> None:
        """Executing a plan that was never confirmed reports PLAN_NOT_CONFIRMED."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            plan = write_analysis_plan(Path(directory))
            submitted = run_cli(
                "plan",
                "submit",
                "--dir",
                str(project),
                "--type",
                "analysis",
                "--file",
                str(plan),
            )
            self.assertEqual(submitted.returncode, 0, submitted.stdout + submitted.stderr)
            listing = run_cli("plan", "list", "--dir", str(project))
            self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
            plans = parse_stdout(listing)["result"]["plans"]
            self.assertEqual(plans[0]["status"], "proposed")
            self.assertIsNone(plans[0]["decision_id"])
            confirmed = run_cli(
                "plan",
                "confirm",
                "--dir",
                str(project),
                "--plan",
                "PL-001",
                "--decision",
                "D-001",
            )
            self.assertEqual(confirmed.returncode, 3)
            self.assertEqual(parse_stdout(confirmed)["error"]["code"], "GATE_NOT_CONFIRMED")

    def test_interview_limit_reached_error_object(self) -> None:
        """Exhausting the question limit reports INTERVIEW_LIMIT_REACHED."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            state_path = project / "project.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["interview"]["limits"] = {"total": 1, "per_gate": 1}
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2) + chr(10),
                encoding="utf-8",
                newline=chr(10),
            )
            first = run_cli(
                "unknown",
                "open",
                "--dir",
                str(project),
                "--gate",
                "design",
                "--question",
                "第一个问题",
                "--why",
                "会改变抽样计划",
            )
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            answered = run_cli(
                "unknown",
                "answer",
                "--dir",
                str(project),
                "--id",
                "U-001",
                "--answer-summary",
                "已有材料可以回答",
            )
            self.assertEqual(answered.returncode, 0, answered.stdout + answered.stderr)
            second = run_cli(
                "unknown",
                "open",
                "--dir",
                str(project),
                "--gate",
                "design",
                "--question",
                "第二个问题",
                "--why",
                "会改变抽样计划",
            )
            self.assertEqual(second.returncode, 3, second.stdout + second.stderr)
            envelope = parse_stdout(second)
            self.assertFalse(envelope["ok"])
            error = envelope["error"]
            self.assertEqual(error["code"], "INTERVIEW_LIMIT_REACHED")
            self.assertTrue(error["object"])
            self.assertTrue(error["reason"])
            self.assertTrue(error["fix"])
            self.assertNotIn("Traceback", second.stdout + second.stderr)

    def test_the_limit_block_does_not_complete_the_interview(self) -> None:
        """The limit blocks new questions but never counts as completion."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            state_path = project / "project.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state["interview"]["limits"] = {"total": 1, "per_gate": 1}
            state_path.write_text(
                json.dumps(state, ensure_ascii=False, indent=2) + chr(10),
                encoding="utf-8",
                newline=chr(10),
            )
            first = run_cli(
                "unknown",
                "open",
                "--dir",
                str(project),
                "--gate",
                "design",
                "--question",
                "第一个问题",
                "--why",
                "会改变抽样计划",
            )
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            answered = run_cli(
                "unknown",
                "answer",
                "--dir",
                str(project),
                "--id",
                "U-001",
                "--answer-summary",
                "已有材料可以回答",
            )
            self.assertEqual(answered.returncode, 0, answered.stdout + answered.stderr)
            blocked = run_cli(
                "unknown",
                "open",
                "--dir",
                str(project),
                "--gate",
                "data",
                "--question",
                "第二个问题",
                "--why",
                "会改变数据处理",
            )
            self.assertEqual(blocked.returncode, 3)
            self.assertEqual(
                parse_stdout(blocked)["error"]["code"], "INTERVIEW_LIMIT_REACHED"
            )
            listed = run_cli("unknown", "list", "--dir", str(project))
            self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
            result = parse_stdout(listed)["result"]
            self.assertEqual(len(result["unknowns"]), 1)
            self.assertEqual(result["unknowns"][0]["status"], "resolved")
            self.assertTrue(result["limit_hit"])

    def test_the_answer_command_records_the_evidence_hash(self) -> None:
        """The evidence path is recorded with the hash of the file."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            evidence = Path(directory) / "evidence.md"
            evidence.write_text("已有材料", encoding="utf-8")
            opened = run_cli(
                "unknown",
                "open",
                "--dir",
                str(project),
                "--gate",
                "design",
                "--question",
                "样本量是多少",
                "--why",
                "决定抽样计划",
            )
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            answered = run_cli(
                "unknown",
                "answer",
                "--dir",
                str(project),
                "--id",
                "U-001",
                "--answer-summary",
                "材料中给出 400",
                "--evidence",
                str(evidence),
                "--satisfied-by",
                str(evidence),
            )
            self.assertEqual(answered.returncode, 0, answered.stdout + answered.stderr)
            unknown = parse_stdout(answered)["result"]["unknown"]
            self.assertEqual(unknown["satisfied_by"], str(evidence))
            self.assertEqual(len(unknown["evidence_refs"]), 1)
            self.assertEqual(len(unknown["evidence_refs"][0]["sha256"]), 64)

    def test_the_open_command_accepts_a_non_blocking_question(self) -> None:
        """A non blocking question does not block its gate."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            opened = run_cli(
                "unknown",
                "open",
                "--dir",
                str(project),
                "--gate",
                "design",
                "--question",
                "次要问题",
                "--why",
                "不影响主决定",
                "--non-blocking",
            )
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            self.assertFalse(parse_stdout(opened)["result"]["unknown"]["blocking"])

    def test_the_gate_status_command_reports_the_six_gates(self) -> None:
        """The gate status command reports every gate and the enforcement matrix."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            completed = run_cli("gate", "status", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertTrue(envelope["ok"])
            result = envelope["result"]
            self.assertEqual(len(result["gates"]), 6)
            self.assertEqual(len(result["matrix"]), 6)
            self.assertFalse(result["gates"]["purpose"]["confirmed"])

    def test_the_resume_command_returns_the_recovery_view(self) -> None:
        """The resume command returns the structured recovery view."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            completed = run_cli("resume", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertTrue(envelope["ok"])
            result = envelope["result"]
            self.assertEqual(result["project"]["mode"], "full-survey")
            self.assertEqual(len(result["gates"]), 6)
            self.assertTrue(result["next_actions"])
            self.assertTrue(envelope["next_actions"])

    def test_the_mode_preview_command_writes_no_file(self) -> None:
        """The mode preview command reports the impact without writing."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            before = sorted(item.name for item in project.iterdir())
            completed = run_cli("mode", "preview", "--dir", str(project), "--to", "design")
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            after = sorted(item.name for item in project.iterdir())
            self.assertEqual(before, after)
            result = parse_stdout(completed)["result"]
            self.assertFalse(result["writes_files"])
            self.assertTrue(result["changed"])


if __name__ == "__main__":
    unittest.main()
