"""Safety regressions for the v1 runtime bundle script hosted in the v2 tree."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.build_skill_bundle import ROOT, build


class BundleSafetyTests(unittest.TestCase):
    def test_refuses_repository_root_and_ancestors_without_rmtree(self) -> None:
        aliases = (ROOT, ROOT.parent, ROOT.resolve().parent, ROOT / "scripts" / "..")
        with mock.patch("scripts.build_skill_bundle.shutil.rmtree") as mocked_rmtree:
            for target in aliases:
                with self.subTest(target=str(target)):
                    with self.assertRaisesRegex(RuntimeError, "ancestor|repository root"):
                        build(target)
            mocked_rmtree.assert_not_called()

    def test_refuses_to_replace_existing_file_without_rmtree(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "user-file"
            target.write_text("keep", encoding="utf-8")
            with mock.patch("scripts.build_skill_bundle.shutil.rmtree") as mocked_rmtree:
                with self.assertRaisesRegex(RuntimeError, "not a directory"):
                    build(target)
                mocked_rmtree.assert_not_called()
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_refuses_to_replace_non_bundle_directory_without_rmtree(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "user-data"
            target.mkdir()
            sentinel = target / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            with mock.patch("scripts.build_skill_bundle.shutil.rmtree") as mocked_rmtree:
                with self.assertRaisesRegex(RuntimeError, "not a"):
                    build(target)
                mocked_rmtree.assert_not_called()
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_replaces_existing_valid_bundle_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            output = parent / "market-research-pipeline"
            first = build(output)
            (output / "stale-marker.txt").write_text("old", encoding="utf-8")
            second = build(output)
            self.assertEqual(first["version"], second["version"])
            self.assertEqual(first["name"], "market-research-pipeline")
            self.assertFalse((output / "stale-marker.txt").exists())
            self.assertTrue((output / "SKILL.md").exists())
            self.assertEqual(
                sorted(item.name for item in parent.iterdir()), ["market-research-pipeline"]
            )

    def test_validation_failure_removes_staging_and_keeps_old_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            output = parent / "market-research-pipeline"
            build(output)
            sentinel = output / "previous-build.txt"
            sentinel.write_text("previous", encoding="utf-8")
            with mock.patch(
                "scripts.build_skill_bundle.validate_skill",
                side_effect=[None, RuntimeError("injected staging validation failure")],
            ):
                with self.assertRaisesRegex(RuntimeError, "injected staging validation failure"):
                    build(output)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "previous")
            self.assertEqual(sorted(item.name for item in parent.iterdir()), [output.name])

    def test_rename_failure_restores_previous_bundle_and_cleans_staging(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            output = parent / "market-research-pipeline"
            build(output)
            sentinel = output / "previous-build.txt"
            sentinel.write_text("previous", encoding="utf-8")
            original_rename = Path.rename
            calls: list[tuple[str, str]] = []

            def fail_staging_promotion(path: Path, target: Path) -> Path:
                calls.append((path.name, Path(target).name))
                if len(calls) == 2:
                    raise OSError("injected rename failure")
                return original_rename(path, target)

            with mock.patch.object(Path, "rename", new=fail_staging_promotion):
                with self.assertRaisesRegex(OSError, "injected rename failure"):
                    build(output)
            self.assertGreaterEqual(len(calls), 3)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "previous")
            self.assertEqual(sorted(item.name for item in parent.iterdir()), [output.name])


if __name__ == "__main__":
    unittest.main()
