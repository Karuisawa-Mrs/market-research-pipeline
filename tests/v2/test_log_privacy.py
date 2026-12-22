"""Privacy and retention regressions for internal CLI diagnostic logs."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from mrp.cli import main as cli_main


class InternalLogPrivacyTests(unittest.TestCase):
    def test_default_log_location_is_per_user_not_shared_temp_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            if os.name == "nt":
                environment = {
                    "LOCALAPPDATA": str(root / "local"),
                    "USERPROFILE": str(root / "profile"),
                }
                expected = root / "local" / "mrp" / "logs"
            elif sys.platform == "darwin":
                environment = {"HOME": str(root / "home")}
                expected = root / "home" / "Library" / "Logs" / "mrp"
            else:
                environment = {
                    "HOME": str(root / "home"),
                    "XDG_STATE_HOME": str(root / "state"),
                }
                expected = root / "state" / "mrp" / "logs"
            with mock.patch.dict(os.environ, environment, clear=True):
                path = cli_main.write_internal_error_log(["doctor"], RuntimeError("boom"))
            self.assertIsNotNone(path)
            assert path is not None
            self.assertTrue(path.is_file())
            self.assertEqual(path.parent, expected)
            self.assertNotEqual(path.parent, Path(tempfile.gettempdir()) / "mrp-logs")

    @unittest.skipIf(os.name == "nt", "POSIX mode bits are not available on Windows")
    def test_log_directory_and_file_are_owner_only_even_if_directory_existed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log_dir = Path(directory) / "logs"
            log_dir.mkdir(mode=0o777)
            os.chmod(log_dir, 0o777)
            with mock.patch.dict(os.environ, {"MRP_LOG_DIR": str(log_dir)}):
                path = cli_main.write_internal_error_log(["doctor"], RuntimeError("boom"))
            self.assertIsNotNone(path)
            assert path is not None
            self.assertEqual(stat.S_IMODE(log_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    @unittest.skipIf(os.name == "nt", "symlink creation is optional on Windows")
    def test_symlinked_log_directory_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actual = root / "actual"
            actual.mkdir()
            link = root / "logs"
            try:
                os.symlink(actual, link, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("当前环境不支持创建目录符号链接")
            with mock.patch.dict(os.environ, {"MRP_LOG_DIR": str(link)}):
                path = cli_main.write_internal_error_log(["doctor"], RuntimeError("boom"))
            self.assertIsNone(path)
            self.assertEqual(list(actual.iterdir()), [])

    def test_argument_values_paths_and_secrets_are_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log_dir = root / "logs"
            case_dir = root / "case-alice-9471"
            input_path = case_dir / "survey.csv"
            title = "Alice Example private respondent"
            argv = [
                "inspect",
                "--dir",
                str(case_dir),
                "--input",
                str(input_path),
                "--title",
                title,
                "--format",
                "text",
            ]
            try:
                raise RuntimeError(
                    f"failed reading {input_path} token=opaque-token-9471 "
                    "Authorization: Bearer abcdef123456 "
                    "email=alice.private@example.com"
                )
            except RuntimeError as caught:
                original = caught
            with mock.patch.dict(os.environ, {"MRP_LOG_DIR": str(log_dir)}):
                path = cli_main.write_internal_error_log(argv, original)
            self.assertIsNotNone(path)
            assert path is not None
            body = path.read_text(encoding="utf-8")
            self.assertIn("Traceback", body)
            self.assertIn("RuntimeError", body)
            self.assertIn("failed reading", body)
            self.assertIn("--input", body)
            self.assertIn("<redacted-argument>", body)
            for sensitive in (
                str(case_dir),
                str(input_path),
                title,
                "opaque-token-9471",
                "abcdef123456",
                "alice.private@example.com",
            ):
                self.assertNotIn(sensitive, body)

    def test_log_count_age_and_size_are_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log_dir = Path(directory) / "logs"
            log_dir.mkdir()
            now = time.time()
            unrelated = log_dir / "keep-me.txt"
            unrelated.write_text("not an MRP log", encoding="utf-8")
            stale_paths: list[Path] = []
            for index in range(cli_main._LOG_MAX_FILES + 4):
                old = log_dir / f"mrp-internal-20200101T000000Z-{100 + index}-{index:08x}.log"
                old.write_text("old diagnostic\n", encoding="utf-8")
                os.utime(old, (now - 10_000 + index, now - 10_000 + index))
                stale_paths.append(old)
            with mock.patch.dict(os.environ, {"MRP_LOG_DIR": str(log_dir)}):
                path = cli_main.write_internal_error_log(["doctor"], RuntimeError("boom"))
            self.assertIsNotNone(path)
            assert path is not None
            self.assertTrue(path.is_file())
            self.assertTrue(unrelated.is_file())
            logs = [
                item
                for item in log_dir.iterdir()
                if item.is_file() and cli_main._LOG_FILE_RE.fullmatch(item.name)
            ]
            self.assertLessEqual(len(logs), cli_main._LOG_MAX_FILES)
            self.assertLessEqual(
                sum(item.stat().st_size for item in logs), cli_main._LOG_MAX_TOTAL_BYTES
            )
            self.assertFalse(stale_paths[0].exists())

            # Age expiry also applies when the count is below the quota.
            ancient = log_dir / "mrp-internal-20190101T000000Z-99-00000063.log"
            ancient.write_text("ancient\n", encoding="utf-8")
            expired = now - cli_main._LOG_RETENTION_SECONDS - 100
            os.utime(ancient, (expired, expired))
            with mock.patch.dict(os.environ, {"MRP_LOG_DIR": str(log_dir)}):
                newer = cli_main.write_internal_error_log(["doctor"], RuntimeError("second"))
            self.assertIsNotNone(newer)
            self.assertFalse(ancient.exists())

    def test_oversized_diagnostic_is_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log_dir = Path(directory) / "logs"
            huge = "SENSITIVE-" + "x" * (cli_main._LOG_MAX_FILE_BYTES * 2)
            try:
                raise RuntimeError(huge)
            except RuntimeError as caught:
                original = caught
            with mock.patch.dict(os.environ, {"MRP_LOG_DIR": str(log_dir)}):
                path = cli_main.write_internal_error_log(["doctor"], original)
            self.assertIsNotNone(path)
            assert path is not None
            self.assertLessEqual(path.stat().st_size, cli_main._LOG_MAX_FILE_BYTES)
            with path.open("rb") as stream:
                stream.seek(-64, os.SEEK_END)
                self.assertIn(b"diagnostic truncated", stream.read())


if __name__ == "__main__":
    unittest.main()
