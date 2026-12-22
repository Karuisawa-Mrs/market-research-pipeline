"""Subprocess helpers for v2 CLI tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
SCRIPT = ROOT / "scripts" / "mrp_v2.py"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def run_cli(
    *args: str,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run scripts/mrp_v2.py in a child process with UTF-8 captured output."""

    merged = os.environ.copy() if env is None else env
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        cwd=str(cwd or ROOT),
        env=merged,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def run_python_snippet(
    code: str,
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run an inline Python snippet from the repository root."""

    merged = os.environ.copy() if env is None else env
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(ROOT),
        env=merged,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def parse_stdout(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """Parse the single JSON object printed to stdout."""

    payload = json.loads(completed.stdout)
    if not isinstance(payload, dict):
        raise AssertionError("stdout JSON envelope must be an object")
    return payload
