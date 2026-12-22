"""Static security and release-integrity checks for GitHub Actions workflows."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _steps(job: dict) -> list[dict]:
    return job.get("steps", [])


class WorkflowPolicyTests(unittest.TestCase):
    def test_every_action_is_pinned_to_a_full_commit_sha(self) -> None:
        for name in ("ci.yml", "release.yml"):
            with self.subTest(workflow=name):
                data = _load(name)
                for job_id, job in data["jobs"].items():
                    for step in _steps(job):
                        if "uses" in step:
                            with self.subTest(workflow=name, job=job_id, step=step.get("name")):
                                self.assertRegex(step["uses"], SHA_PIN)

    def test_ci_is_read_only_and_covers_supported_python_and_host_smokes(self) -> None:
        data = _load("ci.yml")
        self.assertEqual(data["permissions"], {"contents": "read"})
        for job in data["jobs"].values():
            self.assertNotIn("permissions", job)
        self.assertEqual(
            set(data["jobs"]["test"]["strategy"]["matrix"]["python-version"]),
            {"3.11", "3.12", "3.13", "3.14"},
        )
        package_install = data["jobs"]["package-install"]
        hosts = {entry["os"] for entry in package_install["strategy"]["matrix"]["include"]}
        self.assertIn("windows-latest", hosts)
        self.assertIn("macos-latest", hosts)
        self.assertIn("ubuntu-latest", hosts)
        commands = "\n".join(
            str(step.get("run", "")) for step in _steps(package_install)
        )
        self.assertIn("wheel_smoke.py --skip-release-tools", commands)
        wheel_commands = "\n".join(str(step.get("run", "")) for step in _steps(data["jobs"]["wheel"]))
        self.assertIn("twine check --strict", wheel_commands)
        self.assertIn("wheel_smoke.py", wheel_commands)
        layout_commands = "\n".join(str(step.get("run", "")) for step in _steps(data["jobs"]["layout"]))
        self.assertIn("tests/v2/layout tests/v2/test_paths.py", layout_commands)
        self.assertIn("Release layout gate must not skip tests", layout_commands)


class ReleaseWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
        cls.data = _load("release.yml")
        cls.jobs = cls.data["jobs"]

    def test_release_triggers_only_on_version_tags_and_defaults_to_read_only(self) -> None:
        triggers = self.data.get("on", self.data.get(True))
        self.assertEqual(set(triggers), {"push"})
        self.assertEqual(triggers["push"]["tags"], ["v*"])
        self.assertNotIn("pull_request_target", self.raw)
        self.assertNotIn("pull_request:", self.raw)
        self.assertEqual(self.data["permissions"], {"contents": "read"})
        self.assertEqual(self.data["concurrency"]["cancel-in-progress"], False)

    def test_jobs_use_least_privilege_and_protected_environments(self) -> None:
        self.assertNotIn("permissions", self.jobs["validate"])
        self.assertNotIn("permissions", self.jobs["build"])
        self.assertEqual(
            self.jobs["attest"]["permissions"],
            {"contents": "read", "id-token": "write", "attestations": "write"},
        )
        self.assertNotIn("environment", self.jobs["attest"])
        for job_id, environment in (
            ("publish-testpypi", "testpypi"),
            ("publish-pypi", "pypi"),
            ("publish-github-release", "github-release"),
        ):
            with self.subTest(job=job_id):
                job = self.jobs[job_id]
                self.assertEqual(job["environment"]["name"], environment)
                expected = {"contents": "write"} if job_id == "publish-github-release" else {"contents": "read", "id-token": "write"}
                self.assertEqual(job["permissions"], expected)
        for job_id, job in self.jobs.items():
            with self.subTest(job=job_id):
                permissions = job.get("permissions", self.data["permissions"])
                if job_id == "attest":
                    self.assertEqual(permissions, {"contents": "read", "id-token": "write", "attestations": "write"})
                elif job_id == "publish-github-release":
                    self.assertEqual(permissions, {"contents": "write"})
                elif job_id in {"publish-testpypi", "publish-pypi"}:
                    self.assertEqual(permissions, {"contents": "read", "id-token": "write"})
                else:
                    self.assertNotIn("write", permissions.values())

    def test_publish_jobs_use_trusted_publishing_without_static_credentials(self) -> None:
        for forbidden in ("TWINE_PASSWORD", "PYPI_API_TOKEN", "secrets.", "password:", "user:"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.raw)
        for job_id, is_prerelease in (("publish-testpypi", True), ("publish-pypi", False)):
            with self.subTest(job=job_id):
                job = self.jobs[job_id]
                self.assertIn(f"prerelease == '{str(is_prerelease).lower()}'", job["if"])
                self.assertIn("build", job["needs"])
                self.assertIn("attest", job["needs"])
                publisher_steps = [step for step in _steps(job) if step.get("uses", "").startswith("pypa/gh-action-pypi-publish@")]
                self.assertEqual(len(publisher_steps), 1)
                publisher = publisher_steps[0]
                self.assertEqual(publisher["uses"], "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086")
                self.assertEqual(publisher["with"]["packages-dir"], "dist/python/")
                self.assertEqual(publisher["with"]["attestations"], True)
                self.assertNotIn("repository-url", publisher["with"]) if not is_prerelease else None
                if is_prerelease:
                    self.assertEqual(publisher["with"]["repository-url"], "https://test.pypi.org/legacy/")

    def test_artifacts_are_built_once_and_only_downloaded_for_publishing(self) -> None:
        build_commands = "\n".join(str(step.get("run", "")) for step in _steps(self.jobs["build"]))
        self.assertIn("python -m build --sdist --wheel --outdir dist/python .", build_commands)
        self.assertIn("twine check --strict", build_commands)
        install_step = next(step for step in _steps(self.jobs["build"]) if step.get("name") == "Install built wheel for bundle validation")
        self.assertEqual(install_step["run"], "python -m pip install --disable-pip-version-check --no-input dist/python/*.whl")
        self.assertIn("market-research-pipeline-${VERSION}.zip", build_commands)
        self.assertIn("sha256sum python/*.whl python/*.tar.gz skill/*.zip sbom/*.cdx.json > SHA256SUMS", build_commands)
        for job_id in ("publish-testpypi", "publish-pypi", "publish-github-release"):
            with self.subTest(job=job_id):
                job = self.jobs[job_id]
                self.assertIn("build", job["needs"])
                self.assertFalse(
                    any(
                        str(step.get("uses", "")).startswith("actions/checkout@")
                        for step in _steps(job)
                    )
                )
                self.assertTrue(all("uses" in step for step in _steps(job) if "run" not in step))
                self.assertFalse(any("python -m build" in str(step.get("run", "")) for step in _steps(job)))
                self.assertFalse(any("wheel_smoke" in str(step.get("run", "")) for step in _steps(job)))
                checksum_steps = [step for step in _steps(job) if "sha256sum --check SHA256SUMS" in str(step.get("run", ""))]
                self.assertEqual(len(checksum_steps), 1)
        downloads = [step["uses"] for job_id in ("publish-testpypi", "publish-pypi", "publish-github-release") for step in _steps(self.jobs[job_id]) if step.get("uses", "").startswith("actions/download-artifact@")]
        self.assertEqual(set(downloads), {"actions/download-artifact@634f93cb2916e3fdff6788551b99b062d0335ce0"})
        uploads = [step["uses"] for step in _steps(self.jobs["build"]) if step.get("uses", "").startswith("actions/upload-artifact@")]
        self.assertEqual(uploads, ["actions/upload-artifact@330a01c490aca151604b8cf639adc76d48f6c5d4"])

    def test_provenance_sbom_and_release_assets_are_attached(self) -> None:
        all_steps = [step for job in self.jobs.values() for step in _steps(job)]
        provenance = [step for step in all_steps if step.get("uses", "").startswith("actions/attest-build-provenance@")]
        sbom_attestation = [step for step in all_steps if step.get("uses", "").startswith("actions/attest-sbom@")]
        self.assertEqual(len(provenance), 1)
        self.assertEqual(len(sbom_attestation), 1)
        self.assertEqual(provenance[0]["uses"], "actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8")
        self.assertEqual(sbom_attestation[0]["uses"], "actions/attest-sbom@c604332985a26aa8cf1bdc465b92731239ec6b9e")
        self.assertIn("dist/python/*.whl", provenance[0]["with"]["subject-path"])
        self.assertIn("dist/skill/*.zip", provenance[0]["with"]["subject-path"])
        self.assertEqual(sbom_attestation[0]["with"]["subject-path"], "dist/python/*.whl")
        self.assertTrue(sbom_attestation[0]["with"]["sbom-path"].endswith(".cdx.json"))
        build_commands = "\n".join(str(step.get("run", "")) for step in _steps(self.jobs["build"]))
        self.assertNotIn("anchore/sbom-action", self.raw)
        self.assertIn('"cyclonedx-bom==9.0.2"', build_commands)
        self.assertIn('python -m venv "$RUNNER_TEMP/mrp-sbom-venv"', build_commands)
        self.assertIn('"$SBOM_PYTHON" -m pip install --disable-pip-version-check --no-input dist/python/*.whl', build_commands)
        self.assertIn('python -m cyclonedx_py environment "$SBOM_PYTHON"', build_commands)
        # cyclonedx-py's reproducible mode drops serialNumber, but actions/attest
        # requires bomFormat + serialNumber + specVersion for CycloneDX JSON.
        self.assertNotIn("--output-reproducible", build_commands)
        self.assertIn("--validate", build_commands)
        self.assertIn('--output-file "dist/sbom/market-research-pipeline-${VERSION}.cdx.json"', build_commands)
        release_job = self.jobs["publish-github-release"]
        self.assertIn("always()", release_job["if"])
        self.assertIn("needs.publish-testpypi.result == 'success' || needs.publish-pypi.result == 'success'", release_job["if"])
        gh_steps = [step for step in _steps(release_job) if "gh " in str(step.get("run", ""))]
        self.assertEqual(len(gh_steps), 1)
        self.assertIn("dist/SHA256SUMS", gh_steps[0]["run"])
        self.assertIn("dist/sbom/*.cdx.json", gh_steps[0]["run"])
        self.assertIn("--verify-tag", gh_steps[0]["run"])
        self.assertIn("refusing to overwrite assets", gh_steps[0]["run"])


if __name__ == "__main__":
    unittest.main()
