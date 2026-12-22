"""v2 skill/bundle validation: package resources, references and command coverage."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands

ROOT = Path(__file__).resolve().parents[2]


def _copy_skill_tree(destination: Path) -> None:
    destination.mkdir(parents=True)
    shutil.copy2(ROOT / "SKILL.md", destination / "SKILL.md")
    shutil.copytree(ROOT / "references", destination / "references")
    shutil.copytree(
        ROOT / "src" / "mrp",
        destination / "src" / "mrp",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    (destination / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "mrp.py", destination / "scripts" / "mrp.py")


class SkillValidationTests(unittest.TestCase):
    def test_repository_skill_is_v2_complete(self) -> None:
        report = commands.validate_skill(ROOT)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["format"], "v2")
        self.assertEqual(report["runtime_references"], 13)
        self.assertEqual(report["schemas"], 13)
        self.assertEqual(report["assets"], 4)
        self.assertEqual(report["templates"], 2)
        self.assertEqual(len(report["commands"]), 20)
        for command in ("finalize", "fixture", "layout-check", "analyze", "forecast", "review"):
            self.assertIn(command, report["commands"])
        self.assertGreater(report["python_files"], 50)

    def test_missing_reference_missing_command_and_legacy_entry_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-skill-invalid-") as directory:
            tree = Path(directory) / "skill"
            _copy_skill_tree(tree)
            skill = tree / "SKILL.md"
            skill.write_text(
                skill.read_text(encoding="utf-8").replace("finalize", "finish-now"),
                encoding="utf-8",
                newline="\n",
            )
            (tree / "references" / "ethics-integrity.md").unlink()
            (tree / "scripts" / "mrp.py").write_text(
                "from mrp_core.cli import main\nraise SystemExit(main())\n", encoding="utf-8"
            )
            with self.assertRaises(MrpError) as caught:
                commands.validate_skill(tree)
            error = caught.exception
            self.assertEqual(error.code, ErrorCode.RESOURCE_INVALID.value)
            self.assertEqual(error.exit_code, 6)
            details = "\n".join(error.details["errors"])
            self.assertIn("缺少 v2 references 文档：ethics-integrity.md", details)
            self.assertIn("finalize", details)
            self.assertIn("mrp_core", details)
            self.assertTrue(error.fix)

    def test_corrupt_embedded_schema_and_reference_shortage_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-skill-corrupt-") as directory:
            tree = Path(directory) / "skill"
            _copy_skill_tree(tree)
            (tree / "references" / "workflow.md").write_text("# 空\n", encoding="utf-8")
            schema = tree / "src" / "mrp" / "resources" / "schemas" / "state-v2.schema.json"
            schema.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(MrpError) as caught:
                commands.validate_skill(tree)
            errors = caught.exception.details["errors"]
            self.assertTrue(any("references 文档内容过短：workflow.md" in item for item in errors))
            self.assertTrue(any("Schema 无效 state-v2.schema.json" in item for item in errors))

    def test_missing_directory_is_structured_not_file_not_found_traceback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mrp-skill-absent-") as directory:
            with self.assertRaises(MrpError) as caught:
                commands.validate_skill(Path(directory) / "absent")
            self.assertEqual(caught.exception.code, ErrorCode.FILE_NOT_FOUND.value)
            self.assertTrue(caught.exception.fix)


if __name__ == "__main__":
    unittest.main()
