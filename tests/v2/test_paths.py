"""Path protection tests (design section 3.5, problems S0-01 and S0-02).

The fix-batch1 primitives are reused: an output may not overwrite a protected
input, and an existing file may not be overwritten unless it is registered.
The v2 extensions cover the project boundary, containment, symlink escape and
the bundle output rule.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import paths


class PathProtectionTests(unittest.TestCase):
    def test_output_cannot_overwrite_a_protected_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            protected = root / "inputs" / "data.csv"
            protected.parent.mkdir(parents=True)
            protected.write_text("raw", encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                paths.assert_output_not_overwriting(
                    protected, [protected], "质量清洗"
                )
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(protected.read_text(encoding="utf-8"), "raw")

    def test_relative_alias_of_a_protected_input_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            protected = root / "data.csv"
            protected.write_text("raw", encoding="utf-8")
            alias = root / "nested" / ".." / "data.csv"
            with self.assertRaises(MrpError):
                paths.assert_output_not_overwriting(alias, [protected], "质量清洗")

    def test_existing_unregistered_file_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / "inputs" / "manual.csv"
            existing.parent.mkdir(parents=True)
            existing.write_text("keep", encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                paths.assert_existing_output_allowed(existing, [], "模拟")
            self.assertIn("未登记", raised.exception.reason)
            self.assertEqual(existing.read_text(encoding="utf-8"), "keep")

    def test_output_must_stay_inside_the_project_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            root.mkdir()
            outside = Path(directory) / "outside.json"
            with self.assertRaises(MrpError) as raised:
                paths.assert_inside_project(outside, root, "写入")
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)

    def test_output_directory_containing_a_registered_input_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            (root / "inputs").mkdir(parents=True)
            protected = root / "inputs" / "data.csv"
            protected.write_text("raw", encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                paths.assert_not_overlapping(root / "inputs", [protected], "写入")
            self.assertIn("包含", raised.exception.reason)

    def test_output_inside_a_registered_file_path_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            (root / "artifacts").mkdir(parents=True)
            protected = root / "artifacts" / "result.json"
            protected.write_text("{}", encoding="utf-8")
            with self.assertRaises(MrpError):
                paths.assert_not_overlapping(
                    root / "artifacts" / "result.json" / "inner.json",
                    [protected],
                    "写入",
                )

    def test_symlink_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "project"
            outside = base / "outside"
            root.mkdir()
            outside.mkdir()
            link = root / "link"
            try:
                os.symlink(outside, link, target_is_directory=True)
            except (OSError, NotImplementedError, AttributeError):
                link = None
            if link is None:
                self.skipTest("当前环境不支持创建符号链接")
            with self.assertRaises(MrpError) as raised:
                paths.assert_no_symlink_escape(link / "result.json", root, "写入")
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)

    def test_resolved_path_outside_root_is_rejected_by_boundary_check(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "project"
            root.mkdir()
            outside = base / "outside" / "result.json"
            outside.parent.mkdir()
            outside.write_text("{}", encoding="utf-8")
            # A path that resolves outside the project root is rejected even when
            # it is expressed with a relative segment inside the project.
            alias = root / ".." / "outside" / "result.json"
            with self.assertRaises(MrpError) as raised:
                paths.assert_inside_project(alias, root, "写入")
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)

    def test_bundle_output_cannot_be_the_repository_root_or_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            for target in (root, root.parent, root.parent.parent):
                with self.assertRaises(MrpError) as raised:
                    paths.assert_bundle_output_safe(target, root)
                self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)

    def test_bundle_refuses_to_replace_a_directory_without_marker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "user-data"
            target.mkdir()
            (target / "keep.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                paths.assert_bundle_marker(target)
            self.assertIn("不是本工具生成的目录", raised.exception.reason)
            self.assertTrue((target / "keep.txt").exists())

    def test_bundle_accepts_a_directory_with_the_marker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "bundle"
            target.mkdir()
            (target / "bundle-manifest.json").write_text("{}", encoding="utf-8")
            paths.assert_bundle_marker(target)

    def test_dangerous_relative_path_is_rejected(self) -> None:
        with self.assertRaises(MrpError):
            paths.assert_no_dangerous_relative("artifacts/../../escape.json", "写入")
        paths.assert_no_dangerous_relative("artifacts/result.json", "写入")

    def test_atomic_write_replaces_content_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "nested" / "value.json"
            paths.write_text_atomic(target, "first")
            paths.write_text_atomic(target, "second")
            self.assertEqual(target.read_text(encoding="utf-8"), "second")
            siblings = [item.name for item in target.parent.iterdir()]
            self.assertEqual(siblings, ["value.json"])


if __name__ == "__main__":
    unittest.main()
