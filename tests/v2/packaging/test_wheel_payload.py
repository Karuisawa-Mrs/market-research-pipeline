from __future__ import annotations

import email
import email.policy
import tarfile
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

from mrp import __version__
from mrp.engine.doctor import CORE_DEPENDENCIES
from tests.v2.packaging.wheel_smoke import ROOT, SOURCE_VERSION, build_distributions
from tests.v2.test_resources import EXPECTED_RESOURCES


class WheelPayloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._temporary = tempfile.TemporaryDirectory(prefix="mrp-wheel-payload-")
        cls.wheel, cls.sdist = build_distributions(Path(cls._temporary.name))
        with zipfile.ZipFile(cls.wheel) as archive:
            cls.names = set(archive.namelist())
            cls.metadata_name = next(
                name for name in cls.names if name.endswith(".dist-info/METADATA")
            )
            cls.metadata = email.message_from_bytes(
                archive.read(cls.metadata_name), policy=email.policy.default
            )
            cls.license_payload = {
                name: archive.read(name)
                for name in cls.names
                if "/licenses/" in name and not name.endswith("/")
            }

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary.cleanup()

    def test_wheel_ships_every_runtime_resource_and_no_legacy_location(self) -> None:
        shipped = {
            name.removeprefix("mrp/resources/")
            for name in self.names
            if name.startswith("mrp/resources/")
            and not name.endswith("/")
            and not name.endswith("/__init__.py")
        }
        self.assertEqual(shipped, set(EXPECTED_RESOURCES))
        self.assertEqual(len(shipped), 19)
        self.assertFalse(any(name.endswith(".gitkeep") for name in self.names))
        self.assertTrue(any(name.startswith("mrp/resources/schemas/") for name in self.names))
        self.assertTrue(any(name.startswith("mrp/resources/assets/") for name in self.names))
        self.assertTrue(any(name.startswith("mrp/resources/templates/") for name in self.names))

    def test_wheel_declares_both_entry_points_and_optional_extras(self) -> None:
        entry_name = next(name for name in self.names if name.endswith(".dist-info/entry_points.txt"))
        with zipfile.ZipFile(self.wheel) as archive:
            entry_points = archive.read(entry_name).decode("utf-8")
        self.assertIn("mrp = mrp.cli.main:main", entry_points)
        self.assertIn("mrp2 = mrp.cli.main:main", entry_points)
        requires = [str(value) for value in self.metadata.get_all("Requires-Dist", [])]
        self.assertTrue(any(item.startswith("PyMuPDF") and "layout" in item for item in requires))
        self.assertTrue(any(item.startswith("pyreadstat") and "sav" in item for item in requires))

    def test_doctor_core_matrix_matches_declared_runtime_dependencies(self) -> None:
        with (ROOT / "pyproject.toml").open("rb") as stream:
            project = tomllib.load(stream)["project"]
        declared = {
            item.split(">=", 1)[0].split("==", 1)[0].split("[", 1)[0].strip().lower()
            for item in project["dependencies"]
        }
        checked = {distribution.lower() for distribution, _ in CORE_DEPENDENCIES}
        self.assertEqual(checked, declared)
        self.assertIn("seaborn", checked)

    def test_distribution_version_has_one_source(self) -> None:
        with (ROOT / "pyproject.toml").open("rb") as stream:
            configuration = tomllib.load(stream)
        project = configuration["project"]
        self.assertNotIn("version", project)
        self.assertEqual(project["dynamic"], ["version"])
        self.assertEqual(
            configuration["tool"]["setuptools"]["dynamic"]["version"], {"attr": "mrp.__version__"}
        )
        self.assertEqual(SOURCE_VERSION, __version__)
        self.assertEqual(self.metadata["Name"], "market-research-pipeline")
        self.assertEqual(self.metadata["Version"], __version__)
        self.assertEqual(self.wheel.name, f"market_research_pipeline-{__version__}-py3-none-any.whl")
        self.assertEqual(self.sdist.name, f"market_research_pipeline-{__version__}.tar.gz")

    def test_wheel_exposes_public_metadata_and_license_files(self) -> None:
        metadata = self.metadata
        self.assertEqual(metadata["Metadata-Version"], "2.4")
        self.assertEqual(metadata["License-Expression"], "Apache-2.0")
        self.assertEqual(set(metadata.get_all("License-File") or []), {"LICENSE", "NOTICE"})
        self.assertEqual(metadata["Author"], "Karuisawa-Mrs")
        self.assertEqual(metadata["Description-Content-Type"], "text/markdown")
        self.assertEqual(metadata["Requires-Python"], ">=3.11")
        urls = dict(value.split(", ", 1) for value in metadata.get_all("Project-URL") or [])
        repository = "https://github.com/Karuisawa-Mrs/market-research-pipeline"
        self.assertEqual(urls["Homepage"], repository)
        self.assertEqual(urls["Repository"], repository)
        self.assertEqual(urls["Issues"], repository + "/issues")
        self.assertEqual(urls["Release notes"], repository + "/releases")
        self.assertEqual(urls["Changelog"], repository + "/blob/main/CHANGELOG.md")
        classifiers = set(metadata.get_all("Classifier") or [])
        self.assertIn("Development Status :: 5 - Production/Stable", classifiers)
        self.assertNotIn("License :: OSI Approved :: Apache Software License", classifiers)
        for minor in ("3.11", "3.12", "3.13", "3.14"):
            self.assertIn(f"Programming Language :: Python :: {minor}", classifiers)
        raw_payload = metadata.get_payload(decode=True)
        self.assertIsNotNone(raw_payload)
        assert raw_payload is not None
        payload = raw_payload.decode("utf-8").replace("\r\n", "\n").strip()
        self.assertEqual(payload, (ROOT / "README.md").read_text(encoding="utf-8").strip())

        license_directory = self.metadata_name.rsplit("/", 1)[0] + "/licenses"
        self.assertEqual(
            set(self.license_payload),
            {f"{license_directory}/LICENSE", f"{license_directory}/NOTICE"},
        )
        self.assertEqual(self.license_payload[f"{license_directory}/LICENSE"], (ROOT / "LICENSE").read_bytes())
        self.assertEqual(self.license_payload[f"{license_directory}/NOTICE"], (ROOT / "NOTICE").read_bytes())

    def test_sdist_carries_sources_public_files_and_release_metadata(self) -> None:
        prefix = f"market_research_pipeline-{__version__}/"
        with tarfile.open(self.sdist, "r:gz") as archive:
            members = {member.name: member for member in archive.getmembers() if member.isfile()}

            def payload(relative: str) -> bytes:
                extracted = archive.extractfile(members[prefix + relative])
                self.assertIsNotNone(extracted)
                assert extracted is not None
                return extracted.read()

            for name in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
                self.assertEqual(payload(name), (ROOT / name).read_bytes())
            self.assertIn(prefix + "src/mrp/__init__.py", members)
            self.assertIn(prefix + "src/mrp/cli/main.py", members)
            resources = {
                name.removeprefix(prefix + "src/mrp/resources/")
                for name in members
                if name.startswith(prefix + "src/mrp/resources/") and not name.endswith("/__init__.py")
            }
            self.assertEqual(resources, set(EXPECTED_RESOURCES))
            self.assertFalse(
                any(
                    name.startswith((prefix + "docs/", prefix + "tests/", prefix + ".github/", prefix + ".worktrees/"))
                    or "__pycache__" in name
                    or name.endswith((".pyc", ".pyo", ".gitkeep"))
                    for name in members
                )
            )
            metadata = email.message_from_bytes(payload("PKG-INFO"), policy=email.policy.default)
            self.assertEqual(metadata["Name"], "market-research-pipeline")
            self.assertEqual(metadata["Version"], __version__)
            self.assertEqual(metadata["License-Expression"], "Apache-2.0")
            self.assertEqual(set(metadata.get_all("License-File") or []), {"LICENSE", "NOTICE"})
            self.assertEqual(metadata["Description-Content-Type"], "text/markdown")


if __name__ == "__main__":
    unittest.main()
