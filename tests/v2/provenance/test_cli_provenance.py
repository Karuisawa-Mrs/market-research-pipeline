"""CLI subprocess tests for the data track commands (Step 5).

Design section 10.5 requires one subprocess test per command: the happy path
returns exit code 0 with the JSON envelope, and the error path returns the
mapped exit code with the structured error object. A provenance conflict
must exit with code 3 and leave the project untouched.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.v2.helpers import parse_stdout, run_cli


def _confirm_data_gate(directory: Path, project: Path) -> str:
    """Confirm the data gate through the CLI and return the decision id."""

    decision = Path(directory) / "data-decision.json"
    decision.write_text(
        json.dumps(
            {
                "topic": "数据来源",
                "decision": "确认本项目的数据轨来源",
                "rationale": "子进程测试用确认记录",
                "evidence_refs": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
        newline="\n",
    )
    completed = run_cli(
        "gate",
        "confirm",
        "--dir",
        str(project),
        "--gate",
        "data",
        "--decision-file",
        str(decision),
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return parse_stdout(completed)["result"]["decision"]["id"]


def _snapshot(project: Path) -> dict[str, str]:
    """Return a digest of every file of a project, for the zero write check."""

    from mrp.domain.hashing import sha256_file

    result: dict[str, str] = {}
    for path in sorted(Path(project).rglob("*")):
        if path.is_file() and ".mrp" not in path.parts:
            result[path.relative_to(project).as_posix()] = sha256_file(path)
    return result


class DataCliTests(unittest.TestCase):
    """The four data commands through a real CLI child process."""

    def test_inspect_registers_an_input_and_writes_a_profile(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            source = Path(directory) / "data.csv"
            source.write_text("id,score\n1,3\n2,4\n", encoding="utf-8", newline="\n")
            completed = run_cli(
                "inspect",
                "--dir",
                str(project),
                "--input",
                str(source),
                "--origin",
                "real",
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertTrue(envelope["ok"])
            result = envelope["result"]
            self.assertEqual(result["input"]["origin"], "real")
            self.assertTrue(result["profile_path"])
            self.assertTrue((project / result["profile_path"]).is_file())
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_inspect_rejects_an_unknown_origin_with_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            source = Path(directory) / "data.csv"
            source.write_text("id,score\n1,3\n", encoding="utf-8", newline="\n")
            completed = run_cli(
                "inspect",
                "--dir",
                str(project),
                "--input",
                str(source),
                "--origin",
                "unknown-origin",
            )
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            self.assertEqual(envelope["error"]["code"], "INVALID_ARGUMENT")
            self.assertTrue(envelope["error"]["fix"])
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)

    def test_track_status_reports_the_two_slots(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            completed = run_cli("track", "status", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            result = parse_stdout(completed)["result"]
            self.assertEqual(result["mode"], "undecided")
            self.assertIsNone(result["analysis"])
            self.assertIsNone(result["rehearsal"])

    def test_track_set_refuses_an_unregistered_dataset_with_exit_code_3(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            decision_id = _confirm_data_gate(Path(directory), project)
            before = _snapshot(project)
            completed = run_cli(
                "track",
                "set",
                "--dir",
                str(project),
                "--track",
                "analysis",
                "--dataset",
                "IN-404",
                "--decision",
                decision_id,
            )
            self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            self.assertEqual(
                envelope["error"]["code"], "PROVENANCE_TRACK_CONFLICT"
            )
            self.assertTrue(envelope["error"]["object"])
            self.assertTrue(envelope["error"]["reason"])
            self.assertTrue(envelope["error"]["fix"])
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)
            self.assertEqual(before, _snapshot(project))

    def test_a_provenance_conflict_exits_3_and_writes_nothing(self) -> None:
        """A tampered dataset is refused before anything is written."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            source = Path(directory) / "data.csv"
            source.write_text("id,score\n1,3\n2,4\n", encoding="utf-8", newline="\n")
            inspected = run_cli(
                "inspect",
                "--dir",
                str(project),
                "--input",
                str(source),
                "--origin",
                "real",
            )
            self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
            decision_id = _confirm_data_gate(Path(directory), project)
            state_path = project / "project.json"
            state = json.loads(state_path.read_text(encoding="utf-8"))
            entry = state["inputs"][0]
            registered = project / entry["path"]
            registered.write_text("id,score\n1,99\n", encoding="utf-8", newline="\n")
            before = _snapshot(project)
            completed = run_cli(
                "track",
                "set",
                "--dir",
                str(project),
                "--track",
                "analysis",
                "--dataset",
                entry["id"],
                "--decision",
                decision_id,
            )
            self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            self.assertEqual(envelope["error"]["code"], "HASH_MISMATCH")
            self.assertNotIn("Traceback", completed.stdout + completed.stderr)
            self.assertEqual(before, _snapshot(project))

    def test_quality_refuses_an_unconfirmed_plan_with_exit_code_3(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            before = _snapshot(project)
            completed = run_cli(
                "quality", "--dir", str(project), "--plan", "PL-404"
            )
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            self.assertEqual(envelope["error"]["code"], "FILE_NOT_FOUND")
            self.assertEqual(before, _snapshot(project))

    def test_simulate_refuses_an_unconfirmed_plan_with_exit_code_3(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            before = _snapshot(project)
            completed = run_cli(
                "simulate", "--dir", str(project), "--plan", "PL-404"
            )
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            self.assertFalse(envelope["ok"])
            self.assertEqual(envelope["error"]["code"], "FILE_NOT_FOUND")
            self.assertEqual(before, _snapshot(project))

    def test_the_track_command_reports_a_tampered_dataset(self) -> None:
        """The analysis track cannot be set to a dataset whose hash changed."""

        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            created = run_cli("init", "--dir", str(project), "--title", "子进程项目")
            self.assertEqual(created.returncode, 0)
            source = Path(directory) / "data.csv"
            source.write_text("id,score\n1,3\n", encoding="utf-8", newline="\n")
            inspected = run_cli(
                "inspect",
                "--dir",
                str(project),
                "--input",
                str(source),
                "--origin",
                "real",
            )
            self.assertEqual(inspected.returncode, 0)
            decision_id = _confirm_data_gate(Path(directory), project)
            state = json.loads((project / "project.json").read_text(encoding="utf-8"))
            entry = state["inputs"][0]
            (project / entry["path"]).write_text(
                "id,score\n1,99\n", encoding="utf-8", newline="\n"
            )
            completed = run_cli(
                "track",
                "set",
                "--dir",
                str(project),
                "--track",
                "analysis",
                "--dataset",
                entry["id"],
                "--decision",
                decision_id,
            )
            self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
            self.assertEqual(parse_stdout(completed)["error"]["code"], "HASH_MISMATCH")


if __name__ == "__main__":
    unittest.main()
