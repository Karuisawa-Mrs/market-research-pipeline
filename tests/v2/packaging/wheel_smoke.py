"""Build sdist and wheel, then exercise installed copies outside the repository."""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
IGNORED = shutil.ignore_patterns(
    "__pycache__", "*.pyc", "*.pyo", "*.egg-info", ".pytest_cache", ".ruff_cache"
)
METADATA_FILES = ("pyproject.toml", "README.md", "LICENSE", "NOTICE")
RESOURCE_COUNT = 19


def _source_version(root: Path = ROOT) -> str:
    tree = ast.parse((root / "src" / "mrp" / "__init__.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "__version__"
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    raise RuntimeError("src/mrp/__init__.py does not declare a literal __version__")


SOURCE_VERSION = _source_version()


def _clean_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    return env


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"command failed ({completed.returncode}): {' '.join(command)}\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return completed.stdout


def _stage_source(work_root: Path) -> Path:
    source = work_root / "source"
    source.mkdir(parents=True)
    for name in METADATA_FILES:
        path = ROOT / name
        if not path.is_file():
            raise RuntimeError(f"required packaging metadata file is missing: {name}")
        shutil.copy2(path, source / name)
    for name in ("scripts", "src"):
        shutil.copytree(ROOT / name, source / name, ignore=IGNORED)
    return source


def _checked_artifact(directory: Path, pattern: str, expected_name: str, label: str) -> Path:
    artifacts = sorted(directory.glob(pattern))
    if len(artifacts) != 1 or artifacts[0].name != expected_name:
        raise RuntimeError(
            f"expected exactly one freshly built {label} named {expected_name}, found {artifacts}"
        )
    return artifacts[0]


def _check_sdist_payload(sdist: Path) -> None:
    prefix = f"market_research_pipeline-{SOURCE_VERSION}/"
    required = {
        prefix + name
        for name in (
            "PKG-INFO",
            "pyproject.toml",
            "README.md",
            "LICENSE",
            "NOTICE",
            "src/mrp/__init__.py",
            "src/mrp/cli/main.py",
        )
    }
    with tarfile.open(sdist, "r:gz") as archive:
        files = {member.name for member in archive.getmembers() if member.isfile()}
    missing = sorted(required - files)
    if missing:
        raise RuntimeError(f"sdist is missing required files: {missing}")
    resources = {
        name
        for name in files
        if name.startswith(prefix + "src/mrp/resources/")
        and not name.endswith("/__init__.py")
    }
    if len(resources) != RESOURCE_COUNT:
        raise RuntimeError(
            f"sdist carries {len(resources)} runtime resources, expected {RESOURCE_COUNT}"
        )


def build_distributions(work_root: Path) -> tuple[Path, Path]:
    source = _stage_source(work_root)
    output = work_root / "dist"
    output.mkdir()
    _run(
        [
            sys.executable,
            "-m",
            "build",
            "--sdist",
            "--wheel",
            "--outdir",
            str(output),
            str(source),
        ],
        cwd=work_root,
        env=_clean_env(),
    )
    stem = f"market_research_pipeline-{SOURCE_VERSION}"
    wheel = _checked_artifact(output, "*.whl", f"{stem}-py3-none-any.whl", "wheel")
    sdist = _checked_artifact(output, "*.tar.gz", f"{stem}.tar.gz", "sdist")
    if not zipfile.is_zipfile(wheel):
        raise RuntimeError(f"wheel is not a valid ZIP archive: {wheel}")
    _check_sdist_payload(sdist)
    return wheel, sdist


def build_wheel(work_root: Path) -> Path:
    wheel, _ = build_distributions(work_root)
    return wheel


def _verify_installed(
    *,
    python: Path,
    mrp: Path,
    mrp2: Path,
    venv_dir: Path,
    outside: Path,
    project_name: str,
    require_release_tools: bool,
) -> dict[str, object]:
    env = _clean_env()
    version_envelope = json.loads(_run([str(mrp), "--version"], cwd=outside, env=env))
    alias_envelope = json.loads(_run([str(mrp2), "--version"], cwd=outside, env=env))
    for label, envelope in (("mrp", version_envelope), ("mrp2", alias_envelope)):
        if not envelope.get("ok") or envelope.get("result", {}).get("version") != SOURCE_VERSION:
            raise RuntimeError(f"installed {label} reported the wrong version: {envelope}")

    probe = (
        "import importlib.metadata as md, json, mrp; "
        "from mrp.resources import resource_inventory; "
        "inventory = resource_inventory(); "
        "print(json.dumps({'file': mrp.__file__, 'version': mrp.__version__, "
        "'dist_version': md.version('market-research-pipeline'), "
        "'resources': inventory['count'], 'resources_sha256': inventory['sha256']}))"
    )
    location = json.loads(_run([str(python), "-c", probe], cwd=outside, env=env))
    module_file = Path(location["file"]).resolve()
    if not module_file.is_relative_to(venv_dir.resolve()):
        raise RuntimeError(f"mrp was not imported from the isolated venv: {module_file}")
    if location["version"] != SOURCE_VERSION or location["dist_version"] != SOURCE_VERSION:
        raise RuntimeError(f"installed package version mismatch: {location}")
    if location["resources"] != RESOURCE_COUNT:
        raise RuntimeError(f"installed package lacks runtime resources: {location}")

    project = outside / project_name
    doctor_ok: bool | None = None
    draft_ready: bool | None = None
    release_ready: bool | None = None
    if require_release_tools:
        doctor = json.loads(
            _run(
                [str(mrp), "doctor", "--dir", str(project), "--format", "json"],
                cwd=outside,
                env=env,
            )
        )
        if not doctor.get("ok"):
            raise RuntimeError(f"installed package doctor failed: {doctor}")
        result = doctor["result"]
        resources = result["resources"]
        doctor_ok = bool(result["ok"])
        draft_ready = bool(result.get("draft_ready"))
        release_ready = bool(result.get("release_ready"))
        if result.get("runtime_version") != SOURCE_VERSION:
            raise RuntimeError(f"doctor reported the wrong runtime version: {result}")
        if not release_ready or not draft_ready:
            raise RuntimeError(f"installed package is not release/draft ready: {result}")
        if resources["count"] != RESOURCE_COUNT or not resources["ok"]:
            raise RuntimeError(f"doctor lacks packaged resources: {resources}")
        if resources["sha256"] != location["resources_sha256"]:
            raise RuntimeError(f"doctor and import resource digests differ: {resources}")

    initialized = json.loads(
        _run(
            [
                str(mrp),
                "init",
                "--dir",
                str(project),
                "--title",
                "Wheel Smoke",
                "--format",
                "json",
            ],
            cwd=outside,
            env=env,
        )
    )
    if not initialized.get("ok") or not (project / "project.json").is_file():
        raise RuntimeError(f"installed package init failed: {initialized}")
    state = json.loads((project / "project.json").read_text(encoding="utf-8"))
    if state.get("schema_version") != "2.0":
        raise RuntimeError(f"unexpected initialized state: {state.get('schema_version')}")
    return {
        "installed_version": location["version"],
        "dist_version": location["dist_version"],
        "module_file": str(module_file),
        "doctor_ok": doctor_ok,
        "draft_ready": draft_ready,
        "release_ready": release_ready,
        "resources": location["resources"],
        "resources_sha256": location["resources_sha256"],
        "project_id": initialized["result"]["project_id"],
    }


def smoke(
    *, reuse_host_dependencies: bool = False, require_release_tools: bool = True
) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="mrp-wheel-smoke-") as directory:
        root = Path(directory).resolve()
        if ROOT == root or ROOT in root.parents:
            raise RuntimeError("wheel smoke workspace must live outside the repository")
        wheel, sdist = build_distributions(root)
        venv_dir = root / "venv"
        venv.EnvBuilder(
            with_pip=True, system_site_packages=reuse_host_dependencies
        ).create(venv_dir)
        scripts = venv_dir / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        mrp = scripts / ("mrp.exe" if os.name == "nt" else "mrp")
        mrp2 = scripts / ("mrp2.exe" if os.name == "nt" else "mrp2")
        env = _clean_env()
        install = [
            str(python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-input",
        ]
        if reuse_host_dependencies:
            install.append("--no-deps")
        wheel_spec = str(wheel) + ("[layout]" if require_release_tools else "")
        install.append(wheel_spec)
        _run(install, cwd=root, env=env)
        outside = root / "outside"
        outside.mkdir()
        wheel_result = _verify_installed(
            python=python,
            mrp=mrp,
            mrp2=mrp2,
            venv_dir=venv_dir,
            outside=outside,
            project_name="wheel-project",
            require_release_tools=require_release_tools,
        )

        _run(
            [
                str(python),
                "-m",
                "pip",
                "uninstall",
                "--yes",
                "--disable-pip-version-check",
                "market-research-pipeline",
            ],
            cwd=root,
            env=env,
        )
        _run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-input",
                "--no-deps",
                str(sdist),
            ],
            cwd=root,
            env=env,
        )
        sdist_result = _verify_installed(
            python=python,
            mrp=mrp,
            mrp2=mrp2,
            venv_dir=venv_dir,
            outside=outside,
            project_name="sdist-project",
            require_release_tools=require_release_tools,
        )
        return {
            **wheel_result,
            "wheel": wheel.name,
            "sdist": sdist.name,
            "sdist_install": sdist_result,
            "reuse_host_dependencies": reuse_host_dependencies,
            "require_release_tools": require_release_tools,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reuse-host-dependencies",
        action="store_true",
        help="Local convenience: inherit installed third-party packages, still install this package into the venv.",
    )
    parser.add_argument(
        "--skip-release-tools",
        action="store_true",
        help="Install base dependencies only and skip renderer-dependent doctor checks.",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            smoke(
                reuse_host_dependencies=args.reuse_host_dependencies,
                require_release_tools=not args.skip_release_tools,
            ),
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
