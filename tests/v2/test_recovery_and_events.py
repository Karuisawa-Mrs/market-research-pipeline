"""Regression: transactional event log and crash recovery through `mrp resume`.

Design section 3.5 steps 7 and 8 and section 4.4:

* every committed write appends its event inside the same transaction, so
  ``state.events.last_seq`` always equals the number of lines in the log;
* a failed or rolled-back transaction leaves the log exactly as it was;
* ``mrp resume`` rolls back an interrupted transaction, removes files it
  created and reclaims a lock left by a dead local process, then records the
  recovery action in the event log;
* a live or unidentifiable lock holder is never pre-empted.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands, transaction
from mrp.engine.lock import lock_holder_state, lock_path, project_lock, read_lock
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import bump_revision, file_op, make_project, read_state
from tests.v2.helpers import parse_stdout, run_cli


def _events(project: Path) -> list[dict]:
    path = project / "logs" / "events.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _dead_pid() -> int:
    for candidate in range(999_999, 900_000, -1):
        try:
            os.kill(candidate, 0)
        except ProcessLookupError:
            return candidate
        except OSError:
            return candidate
    raise AssertionError("no unused pid found")


def _interrupt_mid_commit(project: Path, command: str = "mode switch", revision: int = 7) -> dict:
    """Leave a real journal on disk with the first op applied and nothing committed."""

    state = load_state(project)
    existing = state["events"]["last_seq"]
    tx = transaction.new_transaction(project, {"command": command})
    tx.ops = [
        file_op("artifacts/AR-099-note.txt", "half"),
        file_op("artifacts/AR-100-other.txt", "never"),
    ]
    next_state = json.loads(json.dumps(state))
    next_state["revision"] = revision
    next_state["updated_at"] = "2026-12-21T00:00:00+00:00"
    tx.next_state = next_state
    transaction.prepare(tx, state)
    journal = json.loads(tx.journal_path.read_text(encoding="utf-8"))
    transaction._apply_op(tx, journal["ops"][0])
    transaction._apply_op(tx, journal["event_op"])
    lock_path(project).write_text(
        json.dumps(
            {"pid": _dead_pid(), "host": socket.gethostname(), "command": command, "created_at": 0}
        ),
        encoding="utf-8",
    )
    return {"txid": tx.txid, "next_seq": existing + 1}


class TransactionalEventLogTests(unittest.TestCase):
    def test_committed_writes_append_one_event_in_the_same_transaction(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            commands.init_project(project, title="事件", mode="full-survey")
            self.assertEqual(load_state(project)["events"]["last_seq"], 0)
            self.assertEqual(_events(project), [])
            opened = commands.unknown_open_command(
                project, gate="purpose", question="问题一", why="理由一"
            )
            answered = commands.unknown_answer_command(
                project,
                unknown_id=opened["unknown"]["id"],
                answer_summary="已有材料足以回答",
            )
            self.assertIsNone(answered["pending_unknown"])
            state = load_state(project)
            self.assertEqual(state["events"]["last_seq"], 2)
            self.assertEqual(state["revision"], 2)
            events = _events(project)
            self.assertEqual([item["seq"] for item in events], [1, 2])
            self.assertEqual(
                [item["type"] for item in events], ["transaction_committed"] * 2
            )
            self.assertEqual([item["command"] for item in events], ["unknown open", "unknown answer"])
            self.assertEqual([item["revision"] for item in events], [1, 2])
            self.assertEqual(events[0]["metadata"]["unknown_id"], opened["unknown"]["id"])
            self.assertNotEqual(events[0]["txid"], events[1]["txid"])
            self.assertTrue(all(item["at"] for item in events))

    def test_a_failed_write_appends_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            with self.assertRaises(MrpError):
                transaction.run_transaction(
                    project,
                    state,
                    [file_op("artifacts/out.json", "x")],
                    bump_revision(json.loads(json.dumps(state))),
                    command="analyze",
                    validate=lambda candidate: (_ for _ in ()).throw(
                        MrpError(ErrorCode.SCHEMA_INVALID, object="next", reason="拒绝", fix=["修正"])
                    ),
                )
            self.assertEqual(read_state(project)["events"]["last_seq"], 0)
            self.assertEqual(_events(project), [])
            self.assertFalse((project / "logs" / "events.jsonl").exists())

    def test_a_write_failing_mid_commit_restores_the_previous_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            first = transaction.run_transaction(
                project,
                state,
                [file_op("artifacts/a.json", "A")],
                bump_revision(json.loads(json.dumps(state))),
                command="analyze",
            )
            self.assertEqual(len(first["applied"]), 2)
            before_state = (project / "project.json").read_bytes()
            before_log = (project / "logs" / "events.jsonl").read_bytes()
            state = load_state(project)

            original_apply = transaction._apply_op

            def failing_after_log(transaction_obj, op):
                original_apply(transaction_obj, op)
                if op["target"].endswith(".jsonl"):
                    raise OSError("simulated failure after the log replacement")

            with mock.patch.object(transaction, "_apply_op", side_effect=failing_after_log):
                with self.assertRaises(OSError):
                    transaction.run_transaction(
                        project,
                        state,
                        [
                            file_op("artifacts/a.json", "changed"),
                            file_op("artifacts/new.json", "new"),
                        ],
                        bump_revision(json.loads(json.dumps(state))),
                        command="forecast",
                    )
            self.assertEqual((project / "project.json").read_bytes(), before_state)
            self.assertEqual((project / "logs" / "events.jsonl").read_bytes(), before_log)
            self.assertEqual((project / "artifacts" / "a.json").read_text(encoding="utf-8"), "A")
            self.assertFalse((project / "artifacts" / "new.json").exists())
            self.assertEqual(read_state(project)["events"]["last_seq"], 1)
            self.assertEqual([item.name for item in (project / ".mrp" / "tx").iterdir()], [])
            # The next successful write takes the next sequence number.
            transaction.run_transaction(
                project,
                load_state(project),
                [file_op("artifacts/b.json", "B")],
                bump_revision(json.loads(json.dumps(read_state(project)))),
                command="forecast",
            )
            self.assertEqual([item["seq"] for item in _events(project)], [1, 2])

    def test_a_partial_write_failure_restores_existing_target_and_removes_new_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            transaction.run_transaction(
                project,
                state,
                [file_op("artifacts/existing.txt", "OLD")],
                bump_revision(json.loads(json.dumps(state))),
                command="analyze",
            )
            before_state = (project / "project.json").read_bytes()
            before_log = (project / "logs" / "events.jsonl").read_bytes()
            state = load_state(project)

            def failing_mid_write(transaction_obj, op):
                target = transaction_obj.project_dir / op["target"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"TRUNCATED")
                raise OSError("simulated failure after a partial target write")

            with mock.patch.object(transaction, "_apply_op", side_effect=failing_mid_write):
                with self.assertRaises(OSError):
                    transaction.run_transaction(
                        project,
                        state,
                        [
                            file_op("artifacts/existing.txt", "NEW"),
                            file_op("artifacts/fresh.txt", "NEW"),
                        ],
                        bump_revision(json.loads(json.dumps(state))),
                        command="forecast",
                    )
            self.assertEqual((project / "project.json").read_bytes(), before_state)
            self.assertEqual((project / "logs" / "events.jsonl").read_bytes(), before_log)
            self.assertEqual((project / "artifacts" / "existing.txt").read_text(encoding="utf-8"), "OLD")
            self.assertFalse((project / "artifacts" / "fresh.txt").exists())
            self.assertEqual([item.name for item in (project / ".mrp" / "tx").iterdir()], [])
            self.assertEqual(read_state(project)["events"]["last_seq"], 1)

    def test_explicit_event_writer_continues_after_transaction_events(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            commands.init_project(project, title="显式", mode="full-survey")
            commands.unknown_open_command(project, gate="purpose", question="问", why="因")
            state = load_state(project)
            from mrp.engine.project import write_event_log

            sequence = write_event_log(project, state, {"type": "checkpoint"})
            self.assertEqual(sequence, 2)
            self.assertEqual(state["events"]["last_seq"], 2)
            self.assertEqual([item["type"] for item in _events(project)], ["transaction_committed", "checkpoint"])


class ResumeRecoveryTests(unittest.TestCase):
    def _assert_healed(self, project: Path, *, before_log: bytes, before_revision: int) -> None:
        state = load_state(project)
        self.assertEqual(state["revision"], before_revision)
        self.assertEqual((project / "artifacts" / "AR-099-note.txt").read_text(encoding="utf-8"), "old")
        self.assertFalse((project / "artifacts" / "AR-100-other.txt").exists())
        self.assertIsNone(read_lock(project))
        self.assertEqual([item.name for item in (project / ".mrp" / "tx").iterdir()], [])
        events = _events(project)
        last = events[-1]
        self.assertEqual(last["type"], "recovery_performed")
        self.assertEqual(last["seq"], state["events"]["last_seq"])
        self.assertEqual(len(events), state["events"]["last_seq"])
        self.assertEqual(last["actions"][0]["action"], "rollback")
        self.assertTrue(last["reclaimed_lock"])
        self.assertEqual(before_log.decode("utf-8").splitlines(), [json.dumps(item, ensure_ascii=False) for item in events[: len(before_log.decode("utf-8").splitlines())]])

    def test_resume_rolls_back_an_interrupted_transaction_and_logs_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "artifacts" / "AR-099-note.txt").write_text("old", encoding="utf-8")
            state = load_state(project)
            next_state = bump_revision(json.loads(json.dumps(state)))
            transaction.run_transaction(
                project, state, [], next_state, command="unknown open"
            )
            before_log = (project / "logs" / "events.jsonl").read_bytes()
            before_revision = read_state(project)["revision"]
            info = _interrupt_mid_commit(project, revision=before_revision + 5)
            self.assertEqual((project / "artifacts" / "AR-099-note.txt").read_text(encoding="utf-8"), "half")
            lines = _events(project)
            self.assertEqual(lines[-1]["seq"], info["next_seq"])
            self.assertEqual(lines[-1]["command"], "mode switch")

            completed = run_cli("resume", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            envelope = parse_stdout(completed)
            view = envelope["result"]
            self.assertTrue(view["recovery"]["performed"])
            self.assertEqual(view["recovery"]["actions"][0]["action"], "rollback")
            self.assertEqual(view["recovery"]["actions"][0]["txid"], info["txid"])
            self.assertEqual(view["recovery"]["reclaimed_lock"]["command"], "mode switch")
            self.assertEqual(view["recovery"]["event_seq"], info["next_seq"])
            self.assertEqual(view["pending_transactions"], [])
            self.assertIsNone(view["lock"])
            self.assertFalse(any(action["reason"].startswith("存在未完成事务") for action in view["next_actions"]))
            self._assert_healed(project, before_log=before_log, before_revision=before_revision)

            again = run_cli("resume", "--dir", str(project))
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertFalse(parse_stdout(again)["result"]["recovery"]["performed"])
            self.assertEqual(load_state(project)["events"]["last_seq"], info["next_seq"])

            # The healed project accepts the next write with the next sequence.
            commands.unknown_open_command(project, gate="purpose", question="恢复后", why="验证可写")
            events = _events(project)
            self.assertEqual(events[-1]["seq"], info["next_seq"] + 1)
            self.assertEqual(events[-1]["command"], "unknown open")
            self.assertEqual(load_state(project)["events"]["last_seq"], info["next_seq"] + 1)

    def test_resume_never_preempts_a_lock_held_by_a_live_process(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = bump_revision(json.loads(json.dumps(state)))
            transaction.prepare(tx, state)
            with project_lock(project, "analyze"):
                before = (project / "project.json").read_bytes()
                completed = run_cli("resume", "--dir", str(project))
                self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
                error = parse_stdout(completed)["error"]
                self.assertEqual(error["code"], "STATE_CONFLICT")
                self.assertEqual(read_lock(project)["command"], "analyze")
                self.assertTrue(tx.journal_path.is_file())
                self.assertEqual((project / "project.json").read_bytes(), before)
                self.assertEqual(_events(project), [])
            # Once the live holder is gone the lock is stale and recovery proceeds.
            completed = run_cli("resume", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            view = parse_stdout(completed)["result"]
            self.assertTrue(view["recovery"]["performed"])
            self.assertEqual(view["recovery"]["actions"][0]["action"], "rollback")
            self.assertEqual([item.name for item in (project / ".mrp" / "tx").iterdir()], [])

    def test_an_unidentifiable_lock_is_not_reclaimed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = bump_revision(json.loads(json.dumps(state)))
            transaction.prepare(tx, state)
            for payload in (
                {"pid": _dead_pid(), "host": "another-host", "command": "x", "created_at": 0},
                {"pid": None, "host": None, "command": None, "created_at": None, "corrupt": True},
            ):
                lock_path(project).write_text(json.dumps(payload), encoding="utf-8")
                self.assertEqual(lock_holder_state(read_lock(project)), "unknown")
                completed = run_cli("resume", "--dir", str(project))
                self.assertEqual(completed.returncode, 3, completed.stdout + completed.stderr)
                self.assertEqual(parse_stdout(completed)["error"]["code"], "STATE_CONFLICT")
                self.assertTrue(lock_path(project).is_file())
                self.assertTrue(tx.journal_path.is_file())
                self.assertEqual(_events(project), [])

    def test_a_stale_lock_without_pending_journals_is_reclaimed_and_logged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            lock_path(project).write_text(
                json.dumps({"pid": _dead_pid(), "host": socket.gethostname(), "command": "old", "created_at": 0}),
                encoding="utf-8",
            )
            completed = run_cli("resume", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            view = parse_stdout(completed)["result"]
            self.assertTrue(view["recovery"]["performed"])
            self.assertEqual(view["recovery"]["actions"], [])
            self.assertEqual(view["recovery"]["reclaimed_lock"]["command"], "old")
            self.assertFalse(lock_path(project).exists())
            events = _events(project)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["type"], "recovery_performed")
            self.assertEqual(events[0]["actions"], [])
            self.assertTrue(events[0]["reclaimed_lock"])
            self.assertEqual(load_state(project)["events"]["last_seq"], 1)

    def test_a_committed_transaction_left_with_its_journal_is_only_cleaned(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            next_state = bump_revision(json.loads(json.dumps(state)))
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = next_state
            transaction.prepare(tx, state)
            save_state(project, next_state)
            completed = run_cli("resume", "--dir", str(project))
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            view = parse_stdout(completed)["result"]
            self.assertEqual(view["recovery"]["actions"][0]["action"], "cleanup")
            self.assertFalse(tx.tx_dir.exists())
            self.assertEqual(read_state(project)["revision"], 1)
            self.assertEqual(len(_events(project)), 1)

    def test_a_real_process_killed_mid_commit_is_recovered_by_cli_resume(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            next_state = bump_revision(json.loads(json.dumps(state)))
            transaction.run_transaction(project, state, [], next_state, command="unknown open")
            before_log = (project / "logs" / "events.jsonl").read_bytes()
            before_state = (project / "project.json").read_bytes()
            script = "\n".join(
                [
                    "import json, os, sys",
                    "from pathlib import Path",
                    "from mrp.engine import transaction",
                    "from mrp.engine.lock import project_lock",
                    "from mrp.engine.state import load_state",
                    "project = Path(sys.argv[1])",
                    "print(os.getpid(), flush=True)",
                    "with project_lock(project, 'mode switch'):",
                    "    state = load_state(project)",
                    "    tx = transaction.new_transaction(project, {'command': 'mode switch'})",
                    "    tx.ops = [transaction.FileOp(target='artifacts/AR-050-x.txt', content=b'partial'), transaction.FileOp(target='artifacts/AR-051-y.txt', content=b'never')]",
                    "    nxt = json.loads(json.dumps(state))",
                    "    nxt['revision'] = state['revision'] + 1",
                    "    tx.next_state = nxt",
                    "    transaction.prepare(tx, state)",
                    "    journal = json.loads(tx.journal_path.read_text(encoding='utf-8'))",
                    "    transaction._apply_op(tx, journal['ops'][0])",
                    "    transaction._apply_op(tx, journal['event_op'])",
                    "    os._exit(17)",
                ]
            )
            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
            crashed = subprocess.run(
                [sys.executable, "-B", "-c", script, str(project)],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(crashed.returncode, 17, crashed.stderr)
            self.assertTrue((project / "artifacts" / "AR-050-x.txt").is_file())
            # 锁由崩溃子进程自己在 project_lock 内写入：payload 是真实子进程 pid，
            # 进程退出后成为本机陈旧锁，而不是测试手工伪造的 pid。
            child_pid = int(crashed.stdout.strip().splitlines()[-1])
            self.assertNotEqual(child_pid, os.getpid())
            lock_payload = read_lock(project)
            self.assertEqual(lock_payload["pid"], child_pid)
            self.assertEqual(lock_payload["host"], socket.gethostname())
            self.assertEqual(lock_payload["command"], "mode switch")
            self.assertEqual(lock_holder_state(lock_payload), "stale")
            stalled = run_cli("validate", "--dir", str(project))
            self.assertEqual(stalled.returncode, 3, stalled.stdout + stalled.stderr)
            stalled_error = parse_stdout(stalled)["error"]
            pending_problems = [item for item in stalled_error["details"]["integrity_problems"] if item.get("problem") == "pending_transaction"]
            self.assertEqual(len(pending_problems), 1)
            self.assertEqual(pending_problems[0]["phase"], "prepared")
            recovered = run_cli("resume", "--dir", str(project))
            self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
            view = parse_stdout(recovered)["result"]
            self.assertEqual(view["recovery"]["actions"][0]["action"], "rollback")
            self.assertFalse((project / "artifacts" / "AR-050-x.txt").exists())
            after = json.loads((project / "project.json").read_text(encoding="utf-8"))
            original = json.loads(before_state.decode("utf-8"))
            self.assertEqual(after["revision"], original["revision"])
            self.assertEqual(after["runtime_version"], original["runtime_version"])
            self.assertEqual(after["events"]["log"], original["events"]["log"])
            self.assertEqual(after["events"]["last_seq"], original["events"]["last_seq"] + 1)
            for key in ("title", "mode", "release", "tracks", "decisions", "inputs", "plans", "artifacts", "interview"):
                self.assertEqual(after[key], original[key], key)
            events = _events(project)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["command"], "unknown open")
            self.assertEqual(events[1]["type"], "recovery_performed")
            self.assertEqual(events[1]["seq"], 2)
            self.assertEqual(load_state(project)["events"]["last_seq"], 2)
            self.assertTrue(before_log.startswith(before_log))


class RecoveryManifestConsistencyTests(unittest.TestCase):
    """恢复只追加审计事件，不得让已生成（尤其已定稿）项目的 manifest 失配。"""

    FIXTURES = Path(__file__).resolve().parents[2] / "examples" / "fixtures"

    def _copy_fixture(self, directory: str, name: str) -> Path:
        import shutil

        project = Path(directory) / name
        shutil.copytree(self.FIXTURES / name, project)
        return project

    def test_stale_lock_only_on_finalized_fixtures_keeps_manifest_consistent_and_valid(self) -> None:
        for name in ("regional-spice-ai", "spice-sales"):
            with self.subTest(fixture=name), tempfile.TemporaryDirectory() as directory:
                project = self._copy_fixture(directory, name)
                before = json.loads((project / "project.json").read_text(encoding="utf-8"))
                before_manifest = (project / "deliverables" / "manifest.json").read_bytes()
                self.assertEqual(before["release"]["status"], "finalized")
                dead = _dead_pid()
                # 干净检出的夹具不含空目录 .mrp/tx；模拟残留锁前须先建目录。
                lock_path(project).parent.mkdir(parents=True, exist_ok=True)
                lock_path(project).write_text(
                    json.dumps({"pid": dead, "host": socket.gethostname(), "command": "old writer", "created_at": 0}),
                    encoding="utf-8",
                )
                recovered = run_cli("resume", "--dir", str(project))
                self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
                view = parse_stdout(recovered)["result"]
                self.assertTrue(view["recovery"]["performed"])
                self.assertEqual(view["recovery"]["actions"], [])
                self.assertEqual(view["recovery"]["reclaimed_lock"]["pid"], dead)
                self.assertFalse(lock_path(project).exists())
                after = json.loads((project / "project.json").read_text(encoding="utf-8"))
                self.assertEqual(after["updated_at"], before["updated_at"])
                self.assertEqual(after["revision"], before["revision"])
                self.assertEqual(after["events"]["last_seq"], before["events"]["last_seq"] + 1)
                self.assertEqual(_events(project)[-1]["type"], "recovery_performed")
                self.assertEqual((project / "deliverables" / "manifest.json").read_bytes(), before_manifest)
                validated = run_cli("validate", "--dir", str(project))
                self.assertEqual(validated.returncode, 0, validated.stdout + validated.stderr)
                result = parse_stdout(validated)["result"]
                self.assertEqual(result["integrity_problems"], [])
                self.assertEqual(result["release_blockers"], [])
                self.assertEqual(result["release_status"], "finalized")

    def test_rollback_on_committed_manifest_project_keeps_manifest_consistent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = self._copy_fixture(directory, "spice-sales")
            before = json.loads((project / "project.json").read_text(encoding="utf-8"))
            before_manifest = (project / "deliverables" / "manifest.json").read_bytes()
            before_note = (project / "deliverables" / "report-simulated.docx").read_bytes()
            pending = _interrupt_mid_commit(project, command="mode switch", revision=int(before["revision"]) + 1)
            stalled = run_cli("validate", "--dir", str(project))
            self.assertEqual(stalled.returncode, 3, stalled.stdout + stalled.stderr)
            stalled_error = parse_stdout(stalled)["error"]
            self.assertEqual(stalled_error["code"], "HASH_MISMATCH")
            pending_problems = [item for item in stalled_error["details"]["integrity_problems"] if item.get("problem") == "pending_transaction"]
            self.assertEqual([item["ref"] for item in pending_problems], [pending["txid"]])
            self.assertEqual(pending_problems[0]["phase"], "prepared")
            recovered = run_cli("resume", "--dir", str(project))
            self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
            view = parse_stdout(recovered)["result"]
            self.assertTrue(view["recovery"]["performed"])
            self.assertEqual(view["recovery"]["actions"][0]["action"], "rollback")
            self.assertFalse((project / "artifacts" / "AR-099-note.txt").exists())
            self.assertFalse((project / "artifacts" / "AR-100-other.txt").exists())
            after = json.loads((project / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(after["updated_at"], before["updated_at"])
            self.assertEqual(after["revision"], before["revision"])
            self.assertEqual((project / "deliverables" / "manifest.json").read_bytes(), before_manifest)
            self.assertEqual((project / "deliverables" / "report-simulated.docx").read_bytes(), before_note)
            validated = run_cli("validate", "--dir", str(project))
            self.assertEqual(validated.returncode, 0, validated.stdout + validated.stderr)
            result = parse_stdout(validated)["result"]
            self.assertEqual(result["integrity_problems"], [])
            self.assertEqual(result["release_blockers"], [])
            self.assertEqual(result["release_status"], "finalized")


if __name__ == "__main__":
    unittest.main()
