"""Stdlib-only release tag and version-document checks used by automation."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VERSION_DOCS = (
    "README.md",
    "SKILL.md",
    "docs/hosts/install-and-dependencies.md",
)
_TAG = re.compile(
    r"^v(?P<release>(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))"
    r"(?:(?:[-._]?(?P<pre>a|b|rc)[-._]?(?P<pre_n>[1-9]\d*)))?$"
)


def source_version(root: Path = ROOT) -> str:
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
    raise ValueError("src/mrp/__init__.py does not declare a literal __version__")


def declared_version(root: Path = ROOT) -> str:
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if "version" in project:
        raise ValueError("pyproject.toml must not duplicate the runtime version statically")
    if "version" not in project.get("dynamic", []):
        raise ValueError("pyproject.toml must declare version as dynamic")
    dynamic = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    attr = dynamic.get("tool", {}).get("setuptools", {}).get("dynamic", {}).get("version", {}).get("attr")
    if attr != "mrp.__version__":
        raise ValueError(f"unexpected dynamic version source: {attr!r}")
    return source_version(root)


def version_for_tag(tag: str) -> tuple[str, bool]:
    match = _TAG.fullmatch(tag)
    if match is None:
        raise ValueError(f"unsupported release tag: {tag!r}")
    release = match.group("release")
    pre = match.group("pre")
    if pre is None:
        return release, False
    return f"{release}{pre}{int(match.group('pre_n'))}", True


def verify_version_docs(version: str, root: Path = ROOT) -> None:
    missing: list[str] = []
    for relative in VERSION_DOCS:
        path = root / relative
        if not path.is_file() or version not in path.read_text(encoding="utf-8"):
            missing.append(relative)
    if missing:
        raise ValueError(f"version {version} is not documented in: {', '.join(missing)}")


def verify_release_tag(tag: str, root: Path = ROOT, *, check_docs: bool = True) -> dict[str, object]:
    version = declared_version(root)
    expected, prerelease = version_for_tag(tag)
    if expected != version:
        raise ValueError(f"tag {tag!r} maps to version {expected}, but source declares {version}")
    if check_docs:
        verify_version_docs(version, root)
    return {"tag": tag, "version": version, "prerelease": prerelease}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="Git tag to validate, for example v2.1.0")
    parser.add_argument("--github-output", type=Path, help="Append version and prerelease outputs.")
    args = parser.parse_args()
    try:
        result = verify_release_tag(args.tag)
    except (OSError, ValueError) as exc:
        print(f"release validation failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(f"version={result['version']}\n")
            stream.write(f"prerelease={str(result['prerelease']).lower()}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
