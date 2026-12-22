"""Transaction engine tests: staging, journal, commit and crash recovery.

Design section 3.5 and the fault injection list in design section 10.3:
a failure at any stage must leave the previous state and the previous files
intact, and an unfinished journal must be recoverable.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import transaction
from mrp.engine.state import load_state
from mrp.engine.transaction import commit, prepare, run_transaction
from tests.v2.engine_helpers import bump_revision, file_op, make_project, read_state


class TransactionCommitTests(unittest.TestCase):
    def test_commit_writes_files_and_state_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            next_state = bump_revision(dict(state))
            next_state["release"]["status"] = "in_progress"
            result = run_transaction(
                project,
                state,
                [file_op("artifacts/result.json", '{"ok": true}')],
                next_state,
                command="analyze",
            )
            self.assertTrue(result["applied"])
            self.assertEqual(
                (project / "artifacts" / "result.json").read_text(encoding="utf-8"),
                '{"ok": true}',
            )
            stored = read_state(project)
            self.assertEqual(stored["revision"], 1)
            self.assertEqual(stored["release"]["status"], "in_progress")
            self.assertFalse((project / ".mrp" / "tx").exists() and any((project / ".mrp" / "tx").iterdir()))

    def test_failed_prepare_leaves_state_and_files_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "artifacts" / "keep.json").write_text("keep", encoding="utf-8")
            state = load_state(project)
            before = json.dumps(state, ensure_ascii=False, sort_keys=True)
            next_state = bump_revision(dict(state))
            with self.assertRaises(MrpError) as raised:
                run_transaction(
                    project,
                    state,
                    [file_op("../escape.json", "{}")],
                    next_state,
                    command="analyze",
                )
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(
                (project / "artifacts" / "keep.json").read_text(encoding="utf-8"), "keep"
            )
            self.assertEqual(
                json.dumps(read_state(project), ensure_ascii=False, sort_keys=True), before
            )
            self.assertFalse((project.parent / "escape.json").exists())

    def test_journal_records_operations_before_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            journal = json.loads(tx.journal_path.read_text(encoding="utf-8"))
            self.assertEqual(journal["phase"], "prepared")
            self.assertEqual(len(journal["ops"]), 1)
            self.assertEqual(journal["ops"][0]["target"], "artifacts/a.json")
            self.assertTrue(tx.stage_dir.is_dir())
            self.assertFalse((project / "artifacts" / "a.json").exists())
            shutil.rmtree(tx.tx_dir, ignore_errors=True)

    def test_crash_after_partial_replacement_is_rolled_back(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "artifacts" / "one.json").write_text("old-one", encoding="utf-8")
            (project / "artifacts" / "two.json").write_text("old-two", encoding="utf-8")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [
                file_op("artifacts/one.json", "new-one"),
                file_op("artifacts/two.json", "new-two"),
            ]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            original_apply = transaction._apply_op
            calls = {"count": 0}

            def flaky_apply(transaction_obj, op):
                calls["count"] += 1
                if calls["count"] > 1:
                    raise OSError("simulated crash during replacement")
                original_apply(transaction_obj, op)

            with mock.patch.object(transaction, "_apply_op", side_effect=flaky_apply):
                with self.assertRaises(OSError):
                    commit(tx)
            self.assertEqual(
                (project / "artifacts" / "one.json").read_text(encoding="utf-8"), "old-one"
            )
            self.assertEqual(
                (project / "artifacts" / "two.json").read_text(encoding="utf-8"), "old-two"
            )

    def test_unfinished_journal_is_rolled_back_on_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "artifacts" / "one.json").write_text("old-one", encoding="utf-8")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/one.json", "new-one")]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            # Simulate a crash after the file replacement but before the commit.
            (project / "artifacts" / "one.json").write_text("new-one", encoding="utf-8")
            actions = transaction.recover(project)
            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0]["action"], "rollback")
            self.assertEqual(
                (project / "artifacts" / "one.json").read_text(encoding="utf-8"), "old-one"
            )
            self.assertFalse(tx.tx_dir.exists())
            self.assertEqual(read_state(project)["revision"], 0)

    def test_committed_journal_is_only_cleaned_up(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            next_state = bump_revision(dict(state))
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = next_state
            prepare(tx, state)
            journal = json.loads(tx.journal_path.read_text(encoding="utf-8"))
            journal["phase"] = "committed"
            tx.journal_path.write_text(
                json.dumps(journal, ensure_ascii=False), encoding="utf-8", newline="\n"
            )
            actions = transaction.recover(project)
            self.assertEqual(actions[0]["action"], "cleanup")
            self.assertFalse(tx.tx_dir.exists())

    def test_next_state_already_on_disk_counts_as_committed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            next_state = bump_revision(dict(state))
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = next_state
            prepare(tx, state)
            # Write the next state as if the commit had completed before the crash.
            from mrp.engine.state import save_state

            save_state(project, next_state)
            actions = transaction.recover(project)
            self.assertEqual(actions[0]["action"], "cleanup")
            self.assertEqual(read_state(project)["revision"], 1)

    def test_transaction_rejects_protected_input_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "inputs").mkdir(parents=True, exist_ok=True)
            (project / "inputs" / "data.csv").write_text("raw", encoding="utf-8")
            state = load_state(project)
            state["inputs"].append(
                {
                    "id": "IN-001",
                    "path": "inputs/data.csv",
                    "sha256": "0" * 64,
                    "bytes": 3,
                    "kind": "dataset",
                    "origin": "real",
                    "row_marker_verified": False,
                    "simulation_audit_id": None,
                    "registered_at": "2026-01-01T00:00:00+00:00",
                }
            )
            with self.assertRaises(MrpError) as raised:
                run_transaction(
                    project,
                    state,
                    [file_op("inputs/data.csv", "clobber")],
                    bump_revision(dict(state)),
                    command="quality",
                )
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(
                (project / "inputs" / "data.csv").read_text(encoding="utf-8"), "raw"
            )

    def test_deliverable_replacement_requires_explicit_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "deliverables").mkdir(parents=True, exist_ok=True)
            (project / "deliverables" / "report.docx").write_text("old", encoding="utf-8")
            state = load_state(project)
            state["artifacts"].append(
                {
                    "id": "AR-001",
                    "kind": "report_docx",
                    "path": "deliverables/report.docx",
                    "sha256": "0" * 64,
                    "bytes": 3,
                    "status": "succeeded",
                    "produced_by": {
                        "command": "render",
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
                run_transaction(
                    project,
                    state,
                    [file_op("deliverables/report.docx", "new")],
                    bump_revision(dict(state)),
                    command="render",
                )
            result = run_transaction(
                project,
                state,
                [file_op("deliverables/report.docx", "new")],
                bump_revision(dict(state)),
                command="render",
                allow_deliverable_replace=["deliverables/report.docx"],
            )
            self.assertTrue(result["applied"])
            self.assertEqual(
                (project / "deliverables" / "report.docx").read_text(encoding="utf-8"), "new"
            )


if __name__ == "__main__":
    unittest.main()
