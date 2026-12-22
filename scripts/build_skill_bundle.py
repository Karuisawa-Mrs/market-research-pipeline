#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
SRC_DIR = ROOT / "src"
# The scripts directory contains mrp.py and mrp_v2.py; never let it precede
# the src package root, including after an editable install put src on
# sys.path without placing it first.
_SRC = str(SRC_DIR)
sys.path[:] = [entry for entry in sys.path if entry != _SRC]
sys.path.insert(0, _SRC)

from mrp import __version__
from mrp.domain.hashing import sha256_file
from mrp.engine.skill import validate_skill

BUNDLE_NAME = "market-research-pipeline"
ARCHIVE_ROOT = BUNDLE_NAME
RUNTIME_ENTRIES = (
    "SKILL.md",
    "README.md",
    "README.en.md",
    "CHANGELOG.md",
    "LICENSE",
    "NOTICE",
    "references",
    "scripts/mrp.py",
    "src/mrp",
)
_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def _validated_output(output: Path) -> Path:
    resolved = output.resolve()
    root = ROOT.resolve()
    if resolved == root or resolved in root.parents:
        raise RuntimeError(
            "Bundle output cannot be the repository root or any ancestor directory: "
            f"{resolved}"
        )
    if resolved.exists():
        if not resolved.is_dir():
            raise RuntimeError(f"Bundle output exists and is not a directory: {resolved}")
        marker = resolved / "bundle-manifest.json"
        if not marker.exists():
            raise RuntimeError(
                "Refusing to replace an existing directory that is not a "
                f"market-research-pipeline bundle: {resolved}"
            )
    return resolved


def _validated_archive_path(archive: Path, output: Path) -> Path:
    resolved = archive.resolve()
    root = ROOT.resolve()
    if resolved == root or resolved in root.parents:
        raise RuntimeError(
            "Bundle archive cannot be the repository root or an ancestor directory: "
            f"{resolved}"
        )
    if resolved == output or output in resolved.parents:
        raise RuntimeError(f"Bundle archive must be outside the unpacked bundle directory: {resolved}")
    if resolved.exists():
        if not resolved.is_file():
            raise RuntimeError(f"Bundle archive exists and is not a file: {resolved}")
        if not zipfile.is_zipfile(resolved):
            raise RuntimeError(
                "Refusing to replace an existing file that is not a "
                f"market-research-pipeline bundle archive: {resolved}"
            )
        with zipfile.ZipFile(resolved) as existing:
            if f"{ARCHIVE_ROOT}/bundle-manifest.json" not in existing.namelist():
                raise RuntimeError(
                    "Refusing to replace an existing file that is not a "
                    f"market-research-pipeline bundle archive: {resolved}"
                )
    return resolved


def _bundle_files(root: Path) -> list[Path]:
    return sorted(
        (path for path in root.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(root).as_posix(),
    )


def _write_archive(bundle_root: Path, target: Path) -> None:
    with zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in _bundle_files(bundle_root):
            arcname = f"{ARCHIVE_ROOT}/{path.relative_to(bundle_root).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=_ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(
                info,
                path.read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )


def _populate_bundle(output: Path) -> dict[str, object]:
    for name in RUNTIME_ENTRIES:
        source = ROOT / name
        destination = output / name
        if not source.exists():
            raise RuntimeError(f"Runtime bundle entry is missing: {name}")
        if source.is_dir():
            shutil.copytree(
                source,
                destination,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "*.egg-info"),
            )
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    files = [
        {
            "path": path.relative_to(output).as_posix(),
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
        }
        for path in _bundle_files(output)
    ]
    manifest = {
        "name": BUNDLE_NAME,
        "version": __version__,
        "files": files,
    }
    (output / "bundle-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def build(output: Path, *, archive: Path | None = None) -> dict[str, object]:
    validate_skill(ROOT)
    output = _validated_output(output)
    archive_target = _validated_archive_path(archive, output) if archive is not None else None
    output.parent.mkdir(parents=True, exist_ok=True)
    if archive_target is not None:
        archive_target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}-build-", dir=output.parent))
    backup: Path | None = None
    archive_backup: Path | None = None
    staged_archive: Path | None = None
    output_installed = False
    archive_installed = False
    try:
        manifest = _populate_bundle(staging)
        validate_skill(staging)
        if archive_target is not None:
            handle, staged_name = tempfile.mkstemp(
                prefix=f".{archive_target.name}-", suffix=".tmp", dir=archive_target.parent
            )
            os.close(handle)
            staged_archive = Path(staged_name)
            _write_archive(staging, staged_archive)
        if output.exists():
            backup = output.with_name(f".{output.name}-backup-{uuid.uuid4().hex}")
            output.rename(backup)
        staging.rename(output)
        output_installed = True
        if archive_target is not None:
            assert staged_archive is not None
            if archive_target.exists():
                archive_backup = archive_target.with_name(
                    f".{archive_target.name}-backup-{uuid.uuid4().hex}"
                )
                archive_target.rename(archive_backup)
            staged_archive.replace(archive_target)
            archive_installed = True
    except Exception:
        if archive_installed and archive_target is not None and archive_target.exists():
            archive_target.unlink()
        if (
            archive_backup is not None
            and archive_backup.exists()
            and archive_target is not None
            and not archive_target.exists()
        ):
            archive_backup.rename(archive_target)
        if output_installed and output.exists():
            shutil.rmtree(output)
        if backup is not None and backup.exists() and not output.exists():
            backup.rename(output)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if staged_archive is not None and staged_archive.exists():
            staged_archive.unlink()
        raise
    if backup is not None and backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    if archive_backup is not None and archive_backup.exists():
        archive_backup.unlink()
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the portable runtime skill bundle")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--archive",
        type=Path,
        help="Also write a deterministic ZIP archive at this path (outside --output).",
    )
    args = parser.parse_args()
    manifest = build(args.output, archive=args.archive)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
