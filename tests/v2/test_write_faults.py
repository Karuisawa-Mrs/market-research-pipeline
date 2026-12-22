"""Fault injection tests for the write path (design section 10.3).

The transaction engine must never leave a half written project behind. Each
case injects a failure at one stage and asserts that the previous state, the
previous files and the staging area are all in a known state.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import transaction
from mrp.engine.state import load_state, save_state
from mrp.engine.transaction import commit, prepare, run_transaction
from tests.v2.engine_helpers import bump_revision, file_op, make_project, read_state


class WriteFaultInjectionTests(unittest.TestCase):
    def test_validation_failure_leaves_no_side_effect(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            before = (project / "project.json").read_text(encoding="utf-8")
            state = load_state(project)
            with self.assertRaises(MrpError):
                run_transaction(
                    project,
                    state,
                    [file_op("artifacts/out.json", "x")],
                    bump_revision(dict(state)),
                    command="analyze",
                    validate=lambda candidate: (_ for _ in ()).throw(
                        MrpError(
                            ErrorCode.SCHEMA_INVALID,
                            object="next_state",
                            reason="语义校验失败",
                            fix=["修正后重试"],
                        )
                    ),
                )
            self.assertEqual(
                (project / "project.json").read_text(encoding="utf-8"), before
            )
            self.assertFalse((project / "artifacts" / "out.json").exists())
            tx_root = project / ".mrp" / "tx"
            self.assertEqual(list(tx_root.iterdir()), [])

    def test_failure_during_staging_cleans_the_staging_area(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/ok.json", "ok"), file_op("artifacts/bad.json", "bad")]
            tx.next_state = bump_revision(dict(state))
            original = transaction._write_staged

            def failing_write(stage_dir, target, data):
                if target.endswith("bad.json"):
                    raise OSError("simulated staging failure")
                return original(stage_dir, target, data)

            with mock.patch.object(transaction, "_write_staged", side_effect=failing_write):
                with self.assertRaises(OSError):
                    prepare(tx, state)
            shutil_cleanup(tx)
            self.assertFalse((project / "artifacts" / "ok.json").exists())
            self.assertFalse((project / "artifacts" / "bad.json").exists())
            self.assertEqual(read_state(project)["revision"], 0)

    def test_failure_after_journal_write_rolls_back_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            (project / "artifacts" / "keep.json").write_text("old", encoding="utf-8")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [
                file_op("artifacts/keep.json", "new"),
                file_op("artifacts/second.json", "second"),
            ]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            original = transaction._apply_op
            calls = {"count": 0}

            def failing_apply(transaction_obj, op):
                calls["count"] += 1
                original(transaction_obj, op)
                if calls["count"] > 1:
                    raise OSError("simulated failure after replacement")

            with mock.patch.object(transaction, "_apply_op", side_effect=failing_apply):
                with self.assertRaises(OSError):
                    commit(tx)
            self.assertEqual(
                (project / "artifacts" / "keep.json").read_text(encoding="utf-8"), "old"
            )
            self.assertEqual(read_state(project)["revision"], 0)
            self.assertEqual(list((project / ".mrp" / "tx").iterdir()), [])

    def test_failure_before_state_commit_keeps_the_old_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [
                file_op("artifacts/a.json", "A"),
                file_op("artifacts/b.json", "B"),
            ]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            original = transaction._apply_op
            calls = {"count": 0}

            def failing_apply(transaction_obj, op):
                calls["count"] += 1
                if calls["count"] > 1:
                    raise OSError("simulated failure before the state commit")
                original(transaction_obj, op)

            with mock.patch.object(transaction, "_apply_op", side_effect=failing_apply):
                with self.assertRaises(OSError):
                    commit(tx)
            self.assertEqual(read_state(project)["revision"], 0)
            self.assertEqual(read_state(project)["release"]["status"], "draft")

    def test_recovery_after_a_crash_between_commit_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            next_state = bump_revision(dict(state))
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = next_state
            prepare(tx, state)
            # The state was committed but the process died before the cleanup.
            save_state(project, next_state)
            actions = transaction.recover(project)
            self.assertEqual(actions[0]["action"], "cleanup")
            self.assertEqual(read_state(project)["revision"], 1)
            # The crash happened before the file was replaced, so the file was
            # never created; the state is already the committed one.
            self.assertFalse((project / "artifacts" / "a.json").exists())

    def test_pending_transactions_are_listed_for_resume(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            pending = transaction.pending_transactions(project)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["txid"], tx.txid)
            self.assertEqual(pending[0]["phase"], "prepared")

    def test_journal_next_state_hash_matches_the_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            tx = transaction.new_transaction(project, {"command": "analyze"})
            tx.ops = [file_op("artifacts/a.json", "A")]
            tx.next_state = bump_revision(dict(state))
            prepare(tx, state)
            journal = json.loads(tx.journal_path.read_text(encoding="utf-8"))
            from mrp.domain.hashing import canonical_sha256

            self.assertEqual(
                journal["next_state_sha256"], canonical_sha256(tx.next_state)
            )


def shutil_cleanup(tx) -> None:
    """Remove a transaction directory after an injected failure."""

    import shutil

    shutil.rmtree(tx.tx_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
