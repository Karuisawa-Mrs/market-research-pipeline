"""Shared helpers for the v2 engine tests (Step 3)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mrp.engine.state import empty_state, save_state  # noqa: E402
from mrp.engine.transaction import FileOp  # noqa: E402


def make_project(
    directory: Path,
    *,
    title: str = "测试项目",
    mode: str = "analyze",
    runtime_version: str = "2.0.0-dev",
) -> Path:
    """Create a minimal v2 project on disk and return its directory."""

    root = Path(directory).resolve()
    for name in ("inputs", "drafts", "plans", "artifacts", "deliverables", "reviews", "logs"):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / ".mrp" / "tx").mkdir(parents=True, exist_ok=True)
    state = empty_state(title, mode, runtime_version=runtime_version)
    save_state(root, state)
    return root


def read_state(project_dir: Path) -> dict[str, Any]:
    """Read the state document of a project."""

    return json.loads((Path(project_dir) / "project.json").read_text(encoding="utf-8"))


def write_state(project_dir: Path, state: dict[str, Any]) -> None:
    """Write the state document of a project."""

    save_state(Path(project_dir), state)


def bump_revision(state: dict[str, Any]) -> dict[str, Any]:
    """Return the state with an incremented revision and a fresh timestamp."""

    from mrp.engine.state import utc_now

    state["revision"] = int(state["revision"]) + 1
    state["updated_at"] = utc_now()
    return state


def make_input_file(project_dir: Path, relative_path: str, content: str) -> Path:
    """Write a file inside the project and return its absolute path."""

    path = Path(project_dir) / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return path


def artifact_entry(
    artifact_id: str,
    *,
    kind: str = "analysis_results",
    path: str = "artifacts/result.json",
    sha256: str = "0" * 64,
    depends_on: list[str] | None = None,
    inputs: list[dict[str, str]] | None = None,
    status: str = "succeeded",
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Build one artifact record for tests."""

    return {
        "id": artifact_id,
        "kind": kind,
        "path": path,
        "sha256": sha256,
        "bytes": 1,
        "status": status,
        "produced_by": {
            "command": "analyze",
            "run_id": "RUN-abcdef123456",
            "app_version": "2.0.0-dev",
            "plan_id": plan_id,
        },
        "inputs": list(inputs or []),
        "depends_on": list(depends_on or []),
        "provenance": {"track": "real", "origin": "real", "chain": []},
        "supersedes": None,
        "created_at": "2026-01-01T00:00:00+00:00",
        "invalidated_at": None,
        "invalidated_by": None,
    }


def input_entry(
    input_id: str,
    *,
    path: str = "inputs/data.csv",
    sha256: str = "0" * 64,
    origin: str = "real",
) -> dict[str, Any]:
    """Build one input record for tests."""

    return {
        "id": input_id,
        "path": path,
        "sha256": sha256,
        "bytes": 1,
        "kind": "dataset",
        "origin": origin,
        "row_marker_verified": False,
        "simulation_audit_id": None,
        "registered_at": "2026-01-01T00:00:00+00:00",
    }


def review_entry(
    review_id: str,
    *,
    artifacts: list[dict[str, str]],
    snapshot_sha256: str = "1" * 64,
    status: str = "completed",
    outcome: str = "passed",
) -> dict[str, Any]:
    """Build one review record for tests."""

    return {
        "id": review_id,
        "sequence": 1,
        "kind": "initial",
        "subject": {"artifacts": artifacts, "snapshot_sha256": snapshot_sha256},
        "status": status,
        "outcome": outcome,
        "findings_ref": "reviews/RV-001-findings.json",
        "coverage": {"lenses": ["integrity"], "reviewer": "tester"},
        "created_at": "2026-01-01T00:00:00+00:00",
        "completed_at": "2026-01-01T01:00:00+00:00",
    }


def file_op(target: str, content: str) -> FileOp:
    """Build a transaction operation carrying text content."""

    return FileOp(target=target, content=content.encode("utf-8"))
