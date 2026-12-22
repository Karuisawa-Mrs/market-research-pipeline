"""Security regressions for crash recovery of tampered transaction journals.

Recovery runs on project directories that may have been copied, synchronized
or received from an untrusted source. It must validate the whole pending set
before restoring or deleting anything and must never follow a path out of the
project into an attacker-controlled backup, target or link/reparse point.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import canonical_sha256, sha256_bytes
from mrp.engine import transaction
from mrp.engine.state import load_state
from tests.v2.engine_helpers import bump_revision, file_op, make_project
from tests.v2.helpers import parse_stdout, run_cli


def _prepare_transaction(
    project: Path,
    operations: list[transaction.FileOp],
) -> transaction.Transaction:
    state = load_state(project)
    tx = transaction.new_transaction(project, {"command": "mode switch"})
    tx.ops = operations
    tx.next_state = bump_revision(json.loads(json.dumps(state)))
    transaction.prepare(tx, state)
    return tx


def _read_journal(tx: transaction.Transaction) -> dict:
    return json.loads(tx.journal_path.read_text(encoding="utf-8"))


def _write_journal(tx: transaction.Transaction, journal: dict) -> None:
    tx.journal_path.write_text(
        json.dumps(journal, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _apply_journal_files(tx: transaction.Transaction) -> None:
    journal = _read_journal(tx)
    for op in journal["ops"]:
        transaction._apply_op(tx, op)


def _directory_link(link: Path, target: Path) -> str:
    """Create a directory symlink, or an NTFS junction where symlinks are unavailable."""

    try:
        os.symlink(target, link, target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if completed.returncode == 0 and link.exists():
            return "junction"
    raise unittest.SkipTest("当前环境无法创建目录符号链接或 junction")


class RecoveryPrevalidationTests(unittest.TestCase):
    def test_traversal_in_later_op_is_refused_before_earlier_restore(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = make_project(base / "project")
            artifact = project / "artifacts" / "one.txt"
            artifact.write_text("old", encoding="utf-8")
            tx = _prepare_transaction(
                project,
                [file_op("artifacts/one.txt", "new"), file_op("artifacts/second.txt", "second")],
            )
            _apply_journal_files(tx)
            self.assertEqual(artifact.read_text(encoding="utf-8"), "new")

            victim = base / "victim.txt"
            victim.write_text("untouched", encoding="utf-8")
            planted_backup = tx.tx_dir / "victim.txt"
            planted_backup.write_bytes(b"hijacked")
            journal = _read_journal(tx)
            journal["ops"][1]["target"] = "../victim.txt"
            journal["ops"][1]["backup_sha256"] = canonical_sha256(
                {"sha256": sha256_bytes(b"hijacked")}
            )
            _write_journal(tx, journal)

            with self.assertRaises(MrpError) as raised:
                transaction.recover(project)
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            # The valid first op would have been rolled back if journals were
            # validated and applied one operation at a time.
            self.assertEqual(artifact.read_text(encoding="utf-8"), "new")
            self.assertEqual(victim.read_text(encoding="utf-8"), "untouched")
            self.assertTrue(planted_backup.is_file())
            self.assertTrue(tx.journal_path.is_file())

            completed = run_cli("resume", "--dir", str(project))
            self.assertNotEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            error = parse_stdout(completed)["error"]
            self.assertEqual(error["code"], ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(artifact.read_text(encoding="utf-8"), "new")
            self.assertEqual(victim.read_text(encoding="utf-8"), "untouched")
            self.assertFalse((project / "logs" / "events.jsonl").exists())

    def test_noncanonical_absolute_and_parent_targets_are_rejected(self) -> None:
        malicious_targets = (
            "/outside.txt",
            "C:/outside.txt",
            "C:\\outside.txt",
            "\\\\server\\share\\outside.txt",
            "..\\outside.txt",
            "artifacts/../../outside.txt",
            "./artifacts/created.txt",
            "artifacts//created.txt",
            "artifacts/created.txt/",
            ".mrp/tx/override.json",
            "project.json",
        )
        for target in malicious_targets:
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                project = make_project(Path(directory) / "project")
                tx = _prepare_transaction(project, [file_op("artifacts/created.txt", "fresh")])
                _apply_journal_files(tx)
                journal = _read_journal(tx)
                journal["ops"][0]["target"] = target
                _write_journal(tx, journal)
                with self.assertRaises(MrpError) as raised:
                    transaction.recover(project)
                self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
                self.assertEqual(
                    (project / "artifacts" / "created.txt").read_text(encoding="utf-8"), "fresh"
                )
                self.assertTrue(tx.tx_dir.is_dir())

    def test_journal_txid_must_match_its_transaction_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            artifact = project / "artifacts" / "one.txt"
            artifact.write_text("old", encoding="utf-8")
            tx = _prepare_transaction(project, [file_op("artifacts/one.txt", "new")])
            _apply_journal_files(tx)
            journal = _read_journal(tx)
            journal["txid"] = "0" * 16 if tx.txid != "0" * 16 else "1" * 16
            _write_journal(tx, journal)

            with self.assertRaises(MrpError) as raised:
                transaction.recover(project)
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)
            self.assertEqual(artifact.read_text(encoding="utf-8"), "new")
            self.assertTrue(tx.journal_path.is_file())

    def test_malformed_journal_is_not_deleted_or_rolled_back(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            tx = _prepare_transaction(project, [file_op("artifacts/created.txt", "fresh")])
            _apply_journal_files(tx)
            tx.journal_path.write_text("{truncated", encoding="utf-8", newline="\n")
            with self.assertRaises(MrpError) as raised:
                transaction.recover(project)
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_JSON.value)
            self.assertEqual(
                (project / "artifacts" / "created.txt").read_text(encoding="utf-8"), "fresh"
            )
            self.assertTrue(tx.tx_dir.is_dir())

    def test_tampered_backup_and_raw_digest_are_rejected_before_restore(self) -> None:
        for mode in ("tampered-backup", "raw-sha256"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                project = make_project(Path(directory) / "project")
                artifact = project / "artifacts" / "one.txt"
                artifact.write_text("old", encoding="utf-8")
                tx = _prepare_transaction(project, [file_op("artifacts/one.txt", "new")])
                _apply_journal_files(tx)
                journal = _read_journal(tx)
                backup = tx.backup_dir / "artifacts" / "one.txt"
                self.assertTrue(backup.is_file())
                if mode == "tampered-backup":
                    backup.write_bytes(b"corrupted")
                else:
                    # The real journal stores canonical_sha256({"sha256": file_digest}),
                    # not the raw file digest. A raw digest must not be accepted.
                    journal["ops"][0]["backup_sha256"] = sha256_bytes(b"old")
                    _write_journal(tx, journal)

                with self.assertRaises(MrpError) as raised:
                    transaction.recover(project)
                self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)
                self.assertEqual(artifact.read_text(encoding="utf-8"), "new")
                self.assertTrue(tx.journal_path.is_file())

    def test_backup_reached_through_directory_link_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = make_project(base / "project")
            tx = _prepare_transaction(project, [file_op("artifacts/nested/new.txt", "payload")])
            outside_backup = base / "outside-backup"
            outside_backup.mkdir()
            outside_payload = b"attacker-controlled-backup"
            (outside_backup / "new.txt").write_bytes(outside_payload)
            _directory_link(tx.backup_dir / "artifacts", outside_backup)
            journal = _read_journal(tx)
            journal["ops"][0]["backup_sha256"] = canonical_sha256(
                {"sha256": sha256_bytes(outside_payload)}
            )
            _write_journal(tx, journal)

            with self.assertRaises(MrpError) as raised:
                transaction.recover(project)
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertFalse((project / "artifacts" / "nested" / "new.txt").exists())
            self.assertTrue((outside_backup / "new.txt").is_file())
            self.assertTrue(tx.journal_path.is_file())

    def test_target_through_directory_link_cannot_delete_outside_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            project = make_project(base / "project")
            tx = _prepare_transaction(project, [file_op("artifacts/linked/new.txt", "fresh")])
            outside = base / "outside"
            outside.mkdir()
            outside_file = outside / "new.txt"
            outside_file.write_text("do not delete", encoding="utf-8")
            _directory_link(project / "artifacts" / "linked", outside)

            with self.assertRaises(MrpError) as raised:
                transaction.recover(project)
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(outside_file.read_text(encoding="utf-8"), "do not delete")
            self.assertTrue(tx.journal_path.is_file())

    def test_new_target_changed_after_crash_is_not_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            tx = _prepare_transaction(project, [file_op("artifacts/created.txt", "fresh")])
            target = project / "artifacts" / "created.txt"
            target.write_text("another-writer", encoding="utf-8")

            with self.assertRaises(MrpError) as raised:
                transaction.recover(project)
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)
            self.assertEqual(target.read_text(encoding="utf-8"), "another-writer")
            self.assertTrue(tx.tx_dir.is_dir())

    def test_partial_new_target_is_still_recognized_and_removed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            tx = _prepare_transaction(project, [file_op("artifacts/created.txt", "fresh-content")])
            target = project / "artifacts" / "created.txt"
            target.write_bytes(b"fresh")  # an interrupted copy2 leaves a valid prefix

            actions = transaction.recover(project)
            self.assertEqual(actions[0]["action"], "rollback")
            self.assertFalse(target.exists())
            self.assertFalse(tx.tx_dir.exists())


if __name__ == "__main__":
    unittest.main()
