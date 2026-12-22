from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.resources import (
    RESOURCE_CATEGORIES,
    read_resource_bytes,
    read_resource_text,
    resource_exists,
    resource_inventory,
    resource_root,
)

SCHEMA_FILES = (
    "analysis-plan-v2.schema.json",
    "forecast-plan-v2.schema.json",
    "layout-report-v2.schema.json",
    "manifest-v2.schema.json",
    "quality-plan-v2.schema.json",
    "questionnaire-plan-v2.schema.json",
    "report-model-v2.schema.json",
    "report-spec-v2.schema.json",
    "review-v2.schema.json",
    "revision-v2.schema.json",
    "sampling-plan-v2.schema.json",
    "simulation-plan-v2.schema.json",
    "state-v2.schema.json",
)
ASSET_FILES = (
    "reference-academic.docx",
    "reference-professional.docx",
    "reference-questionnaire.docx",
    "reference.docx",
)
TEMPLATE_FILES = ("academic.md", "professional.md")
EXPECTED_RESOURCES = sorted(
    [f"schemas/{name}" for name in SCHEMA_FILES]
    + [f"assets/{name}" for name in ASSET_FILES]
    + [f"templates/{name}" for name in TEMPLATE_FILES]
)


class ResourceAccessTests(unittest.TestCase):
    def test_resource_package_has_populated_categories(self) -> None:
        root = resource_root()
        self.assertTrue(root.is_dir())
        self.assertEqual(RESOURCE_CATEGORIES, ("schemas", "assets", "templates"))
        for category in RESOURCE_CATEGORIES:
            self.assertTrue(root.joinpath(category).is_dir(), category)

    def test_shipped_inventory_is_complete_and_deterministic(self) -> None:
        inventory = resource_inventory()
        self.assertEqual(inventory["count"], 19)
        self.assertEqual([entry["path"] for entry in inventory["entries"]], EXPECTED_RESOURCES)
        manifest = ""
        for entry in inventory["entries"]:
            data = read_resource_bytes(entry["path"])
            self.assertGreater(entry["bytes"], 0, entry["path"])
            self.assertEqual(entry["bytes"], len(data))
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())
            manifest += f"{entry['sha256']}  {entry['path']}\n"
        self.assertEqual(inventory["sha256"], hashlib.sha256(manifest.encode("utf-8")).hexdigest())
        self.assertEqual(resource_inventory(), inventory)

    def test_inventory_ignores_code_dotfiles_and_cache_entries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "schemas").mkdir()
            (root / "schemas" / "a.json").write_text("{}\n", encoding="utf-8", newline="\n")
            (root / "assets").mkdir()
            (root / "assets" / "logo.bin").write_bytes(b"abc")
            (root / "assets" / "__pycache__").mkdir()
            (root / "assets" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
            (root / "templates").mkdir()
            (root / "templates" / "readme.md").write_text("hi\n", encoding="utf-8", newline="\n")
            (root / ".gitkeep").write_text("", encoding="utf-8")
            (root / "__init__.py").write_text("", encoding="utf-8")
            inventory = resource_inventory(root=root)
            self.assertEqual(inventory["count"], 3)
            paths = [entry["path"] for entry in inventory["entries"]]
            self.assertEqual(paths, ["assets/logo.bin", "schemas/a.json", "templates/readme.md"])
            expected_manifest = (
                hashlib.sha256(b"abc").hexdigest() + "  assets/logo.bin\n"
                + hashlib.sha256(b"{}\n").hexdigest() + "  schemas/a.json\n"
                + hashlib.sha256(b"hi\n").hexdigest() + "  templates/readme.md\n"
            )
            self.assertEqual(
                inventory["sha256"],
                hashlib.sha256(expected_manifest.encode("utf-8")).hexdigest(),
            )

    def test_missing_resource_raises_structured_error(self) -> None:
        self.assertFalse(resource_exists("schemas/missing.json"))
        with self.assertRaises(MrpError) as raised:
            read_resource_bytes("schemas/missing.json")
        error = raised.exception
        self.assertEqual(error.code, ErrorCode.RESOURCE_MISSING)
        self.assertEqual(error.exit_code, 6)
        self.assertIn("schemas/missing.json", error.object)
        self.assertTrue(error.reason)
        self.assertTrue(error.fix)
        with self.assertRaises(MrpError) as raised_text:
            read_resource_text("schemas/missing.json")
        self.assertEqual(raised_text.exception.code, ErrorCode.RESOURCE_MISSING)

    def test_path_traversal_and_absolute_paths_are_rejected(self) -> None:
        for bad in ("../pyproject.toml", "/etc/passwd", "schemas/../../x.json"):
            with self.assertRaises(MrpError) as raised:
                read_resource_bytes(bad)
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN)
            self.assertEqual(raised.exception.exit_code, 2)
            self.assertTrue(raised.exception.fix)


if __name__ == "__main__":
    unittest.main()
