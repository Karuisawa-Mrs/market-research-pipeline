"""Subprocess regressions for launchers when src is already on sys.path.

This reproduces the editable-install layout from CI: the package root is
importable, but the scripts directory is sys.path[0] and contains mrp.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mrp import __version__ as RUNTIME_VERSION

ROOT = Path(__file__).resolve().parents[2]


def _run(script: Path, *arguments: str, pythonpath: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = pythonpath
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-B", str(script), *arguments],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


class SourceLauncherTests(unittest.TestCase):
    def _assert_version(self, script: Path, *, cwd: Path, pythonpath: str) -> None:
        completed = _run(script, "--version", pythonpath=pythonpath, cwd=cwd)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)
        self.assertNotIn("No module named 'mrp.cli'", completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["command"], "version")
        issuer = payload["result"]
        self.assertEqual(issuer.get("runtime_version") or issuer.get("version"), RUNTIME_VERSION)

    def test_source_launchers_win_over_same_named_scripts_with_pythonpath(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            elsewhere = Path(directory)
            for script in (ROOT / "scripts" / "mrp.py", ROOT / "scripts" / "mrp_v2.py"):
                with self.subTest(script=script.name, layout="src via PYTHONPATH"):
                    self._assert_version(script, cwd=elsewhere, pythonpath=str(ROOT / "src"))
                with self.subTest(script=script.name, layout="duplicate src entries"):
                    duplicated = os.pathsep.join([str(ROOT / "src"), str(ROOT / "src")])
                    self._assert_version(script, cwd=ROOT, pythonpath=duplicated)

    def test_bundle_helper_and_unpacked_launcher_work_with_pythonpath(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            helper = _run(ROOT / "scripts" / "build_skill_bundle.py", "--help", pythonpath=str(ROOT / "src"), cwd=temp)
            self.assertEqual(helper.returncode, 0, helper.stdout + helper.stderr)
            self.assertIn("--output", helper.stdout)
            bundle = temp / "unpacked-runtime"
            built = _run(ROOT / "scripts" / "build_skill_bundle.py", "--output", str(bundle), pythonpath=str(ROOT / "src"), cwd=temp)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            self.assertTrue((bundle / "bundle-manifest.json").is_file())
            launched = _run(bundle / "scripts" / "mrp.py", "--version", pythonpath=str(bundle / "src"), cwd=temp)
            self.assertEqual(launched.returncode, 0, launched.stdout + launched.stderr)
            self.assertTrue(json.loads(launched.stdout)["ok"])
            # A caller may have a different editable src tree ahead of the bundle.
            unrelated = temp / "editable-src"
            unrelated.mkdir()
            imported = _run(bundle / "scripts" / "mrp.py", "--version", pythonpath=os.pathsep.join([str(unrelated), str(bundle / "src")]), cwd=temp)
            self.assertEqual(imported.returncode, 0, imported.stdout + imported.stderr)
            issuer = json.loads(imported.stdout)["result"]
            self.assertEqual(issuer.get("runtime_version") or issuer.get("version"), RUNTIME_VERSION)


if __name__ == "__main__":
    unittest.main()
