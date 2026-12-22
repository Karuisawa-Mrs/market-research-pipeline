"""Release version, tag mapping, and documentation consistency checks."""

from __future__ import annotations

import unittest

from mrp import __version__
from tests.v2.packaging import release_checks
from tests.v2.packaging.wheel_smoke import SOURCE_VERSION


class ReleaseMetadataTests(unittest.TestCase):
    def test_working_tree_declares_the_intended_public_version_once(self) -> None:
        self.assertEqual(__version__, "2.1.2")
        self.assertEqual(SOURCE_VERSION, __version__)
        self.assertEqual(release_checks.declared_version(), __version__)

    def test_pep440_tag_normalization_examples(self) -> None:
        cases = {
            "v2.1.0": ("2.1.0", False),
            "v2.1.0rc1": ("2.1.0rc1", True),
            "v2.1.0-rc.1": ("2.1.0rc1", True),
            "v2.1.0b2": ("2.1.0b2", True),
            "v2.1.0a1": ("2.1.0a1", True),
            "v10.20.30rc4": ("10.20.30rc4", True),
        }
        for tag, expected in cases.items():
            with self.subTest(tag=tag):
                self.assertEqual(release_checks.version_for_tag(tag), expected)

    def test_unsupported_release_tags_are_rejected(self) -> None:
        for tag in (
            "2.1.0",
            "release-v2.1.0",
            "v2.1",
            "v2.1.0.post1",
            "v2.1.0rc0",
            "v2.1.0-rc.1-extra",
            "v2.1.0+local",
        ):
            with self.subTest(tag=tag):
                with self.assertRaises(ValueError):
                    release_checks.version_for_tag(tag)

    def test_stable_release_tag_matches_source_and_rc_requires_matching_prerelease(self) -> None:
        result = release_checks.verify_release_tag("v2.1.2")
        self.assertEqual(result, {"tag": "v2.1.2", "version": "2.1.2", "prerelease": False})
        with self.assertRaisesRegex(ValueError, "maps to version 2.1.2rc1"):
            release_checks.verify_release_tag("v2.1.2-rc.1")
        with self.assertRaisesRegex(ValueError, "maps to version 9.9.9"):
            release_checks.verify_release_tag("v9.9.9")

    def test_release_facing_docs_name_the_runtime_version(self) -> None:
        release_checks.verify_version_docs(__version__)

    def test_readme_and_workflow_use_the_same_public_asset_names(self) -> None:
        readme = (release_checks.ROOT / "README.md").read_text(encoding="utf-8")
        workflow = (release_checks.ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        assets = (
            f"market_research_pipeline-{__version__}-py3-none-any.whl",
            f"market_research_pipeline-{__version__}.tar.gz",
            f"market-research-pipeline-{__version__}.zip",
        )
        for asset in assets:
            with self.subTest(asset=asset):
                self.assertIn(asset, readme)
        self.assertIn('market-research-pipeline-${VERSION}.zip', workflow)
        self.assertIn("--outdir dist/python .", workflow)
        self.assertIn("SHA256SUMS", workflow)
        self.assertIn(".cdx.json", workflow)


if __name__ == "__main__":
    unittest.main()
