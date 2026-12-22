"""Release-integrity regressions for the deterministic skill bundle and archive."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mrp import __version__
from scripts.build_skill_bundle import ARCHIVE_ROOT, ROOT, build


class BundleReleaseTests(unittest.TestCase):
    def test_manifest_and_archive_include_public_files_and_are_reproducible(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-bundle-release-") as directory:
            base = Path(directory)
            archive_name = f"{ARCHIVE_ROOT}-{__version__}.zip"
            first_output = base / "first" / ARCHIVE_ROOT
            first_archive = first_output.parent / archive_name
            first = build(first_output, archive=first_archive)
            second_output = base / "second" / ARCHIVE_ROOT
            second_archive = second_output.parent / archive_name
            second = build(second_output, archive=second_archive)

            self.assertEqual(first, second)
            self.assertEqual(first["name"], ARCHIVE_ROOT)
            self.assertEqual(first["version"], __version__)
            self.assertNotIn("built_at", first)
            manifest_text = (first_output / "bundle-manifest.json").read_text(encoding="utf-8")
            self.assertEqual(manifest_text, (second_output / "bundle-manifest.json").read_text(encoding="utf-8"))
            self.assertNotIn("built_at", manifest_text)

            files = first["files"]
            paths = [entry["path"] for entry in files]
            self.assertEqual(paths, sorted(paths))
            self.assertNotIn("bundle-manifest.json", paths)
            self.assertTrue(
                {
                    "LICENSE",
                    "NOTICE",
                    "README.md",
                    "README.en.md",
                    "CHANGELOG.md",
                    "SKILL.md",
                    "scripts/mrp.py",
                    "src/mrp/__init__.py",
                }
                <= set(paths)
            )
            self.assertFalse(
                any(
                    path.startswith(("docs/", "tests/", ".github/", ".worktrees/"))
                    or "__pycache__" in path
                    or path.endswith((".pyc", ".pyo", ".gitkeep"))
                    for path in paths
                )
            )
            for entry in files:
                payload = (first_output / entry["path"]).read_bytes()
                self.assertEqual(entry["bytes"], len(payload))
                self.assertEqual(entry["sha256"], hashlib.sha256(payload).hexdigest())
            for document in ("LICENSE", "NOTICE", "README.md", "README.en.md", "CHANGELOG.md"):
                self.assertEqual((first_output / document).read_bytes(), (ROOT / document).read_bytes())

            self.assertEqual(first_archive.read_bytes(), second_archive.read_bytes())
            expected_members = sorted(
                [f"{ARCHIVE_ROOT}/{path}" for path in paths] + [f"{ARCHIVE_ROOT}/bundle-manifest.json"]
            )
            with zipfile.ZipFile(first_archive) as archive:
                self.assertEqual(archive.namelist(), expected_members)
                self.assertIsNone(archive.testzip())
                for info in archive.infolist():
                    self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(info.create_system, 3)
                    self.assertEqual(info.external_attr >> 16, 0o100644)
                    self.assertFalse(info.is_dir())
                    self.assertEqual(info.compress_type, zipfile.ZIP_DEFLATED)
                    self.assertTrue(info.filename.startswith(ARCHIVE_ROOT + "/"))
                    self.assertNotIn("..", Path(info.filename).parts)
                self.assertEqual(archive.read(f"{ARCHIVE_ROOT}/LICENSE"), (ROOT / "LICENSE").read_bytes())
                self.assertEqual(archive.read(f"{ARCHIVE_ROOT}/NOTICE"), (ROOT / "NOTICE").read_bytes())
                self.assertEqual(archive.read(f"{ARCHIVE_ROOT}/README.md"), (ROOT / "README.md").read_bytes())

    def test_archive_refuses_unsafe_targets_without_changing_them(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-bundle-targets-") as directory:
            base = Path(directory)
            output = base / ARCHIVE_ROOT
            good_archive = base / f"{ARCHIVE_ROOT}-{__version__}.zip"
            build(output, archive=good_archive)
            good_bytes = good_archive.read_bytes()

            inside = output / "nested.zip"
            with self.assertRaisesRegex(RuntimeError, "outside the unpacked bundle directory"):
                build(output, archive=inside)
            self.assertFalse(inside.exists())

            with self.assertRaisesRegex(RuntimeError, "repository root or an ancestor"):
                build(output, archive=ROOT)
            self.assertTrue((ROOT / "SKILL.md").is_file())

            directory_target = base / "existing-directory.zip"
            directory_target.mkdir()
            keep = directory_target / "keep.txt"
            keep.write_text("keep", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "not a file"):
                build(output, archive=directory_target)
            self.assertEqual(keep.read_text(encoding="utf-8"), "keep")

            plain_file = base / "user-file.zip"
            plain_file.write_bytes(b"not-a-bundle")
            with self.assertRaisesRegex(RuntimeError, "not a market-research-pipeline bundle archive"):
                build(output, archive=plain_file)
            self.assertEqual(plain_file.read_bytes(), b"not-a-bundle")

            unrelated_zip = base / "unrelated.zip"
            with zipfile.ZipFile(unrelated_zip, "w") as archive:
                archive.writestr("other/data.txt", "keep")
            unrelated_bytes = unrelated_zip.read_bytes()
            with self.assertRaisesRegex(RuntimeError, "not a market-research-pipeline bundle archive"):
                build(output, archive=unrelated_zip)
            self.assertEqual(unrelated_zip.read_bytes(), unrelated_bytes)
            self.assertEqual(good_archive.read_bytes(), good_bytes)

    def test_archive_promotion_failure_restores_previous_output_and_archive(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-bundle-rollback-") as directory:
            base = Path(directory)
            output = base / ARCHIVE_ROOT
            archive_path = base / f"{ARCHIVE_ROOT}-{__version__}.zip"
            build(output, archive=archive_path)
            previous_archive = archive_path.read_bytes()
            sentinel = output / "previous-build.txt"
            sentinel.write_text("previous", encoding="utf-8")
            original_replace = Path.replace

            def fail_archive_promotion(source: Path, target: Path) -> Path:
                if Path(target).resolve() == archive_path.resolve():
                    raise OSError("injected archive promotion failure")
                return original_replace(source, target)

            with mock.patch.object(Path, "replace", new=fail_archive_promotion):
                with self.assertRaisesRegex(OSError, "injected archive promotion failure"):
                    build(output, archive=archive_path)

            self.assertTrue(sentinel.is_file())
            self.assertEqual(archive_path.read_bytes(), previous_archive)
            self.assertEqual(
                sorted(path.name for path in base.iterdir()),
                sorted([ARCHIVE_ROOT, archive_path.name]),
            )


if __name__ == "__main__":
    unittest.main()
