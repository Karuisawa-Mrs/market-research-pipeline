"""Engine level implementations of the Step 7 review commands.

Design section 8.2 defines the command surface:
``review submit``, ``review revise``, ``review recheck`` and ``review status``.
A thin ``review limitation-add`` helper action is included under the same
``review`` command so callers can register active limitation entries before
referencing them from ``accepted_limitation`` dispositions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.engine import review as review_engine
from mrp.engine import transaction
from mrp.engine.lock import project_lock
from mrp.engine.state import load_state, utc_now


def _load_project(project_dir: Path) -> tuple[Path, dict[str, Any]]:
    root = Path(project_dir).resolve()
    return root, load_state(root)


def review_submit_command(
    project_dir: Path,
    *,
    findings_file: Path,
    subject: str = "primary",
) -> dict[str, Any]:
    """Submit an initial review bound to the current subject snapshot."""

    root, state = _load_project(project_dir)
    with project_lock(root, "review submit"):
        next_state = json.loads(json.dumps(state))
        prepared = review_engine.prepare_review_submission(
            root,
            next_state,
            findings_file=Path(findings_file),
            subject=subject,
            kind="initial",
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            prepared["ops"],
            next_state,
            command="review submit",
            metadata={
                "review_id": prepared["record"]["id"],
                "sequence": prepared["record"]["sequence"],
                "outcome": prepared["outcome"],
            },
        )
    return {
        "project_dir": str(root),
        "review": prepared["record"],
        "findings_path": prepared["relative_path"],
        "findings_sha256": prepared["sha256"],
        "outcome": prepared["outcome"],
        "blockers": prepared["blockers"],
        "superseded_reviews": prepared["superseded_reviews"],
        "stale_detected": prepared["stale_detected"],
    }


def review_recheck_command(
    project_dir: Path,
    *,
    findings_file: Path,
    subject: str = "primary",
) -> dict[str, Any]:
    """Submit a recheck review that allows new ids and reopens on new blockers."""

    root, state = _load_project(project_dir)
    with project_lock(root, "review recheck"):
        next_state = json.loads(json.dumps(state))
        prepared = review_engine.prepare_review_submission(
            root,
            next_state,
            findings_file=Path(findings_file),
            subject=subject,
            kind="recheck",
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            prepared["ops"],
            next_state,
            command="review recheck",
            metadata={
                "review_id": prepared["record"]["id"],
                "sequence": prepared["record"]["sequence"],
                "outcome": prepared["outcome"],
            },
        )
    return {
        "project_dir": str(root),
        "review": prepared["record"],
        "findings_path": prepared["relative_path"],
        "findings_sha256": prepared["sha256"],
        "outcome": prepared["outcome"],
        "blockers": prepared["blockers"],
        "new_blockers": prepared["new_blockers"],
        "unresolved_previous_blockers": prepared["unresolved_previous_blockers"],
        "superseded_reviews": prepared["superseded_reviews"],
        "stale_detected": prepared["stale_detected"],
    }


def review_revise_command(
    project_dir: Path,
    *,
    revision_file: Path,
) -> dict[str, Any]:
    """Record revision evidence and validate accepted_limitation requirements."""

    root, state = _load_project(project_dir)
    with project_lock(root, "review revise"):
        next_state = json.loads(json.dumps(state))
        prepared = review_engine.prepare_revision(
            root,
            next_state,
            revision_file=Path(revision_file),
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            prepared["ops"],
            next_state,
            command="review revise",
            metadata={
                "review_id": prepared["record"]["review_id"],
                "revision_path": prepared["relative_path"],
            },
        )
    return {
        "project_dir": str(root),
        "revision": prepared["record"],
        "sha256": prepared["sha256"],
        "accepted_limitations": prepared["accepted_limitations"],
        "verified_changes": prepared["verified_changes"],
        "declined_blockers": prepared["declined_blockers"],
        "remaining_blockers": prepared["remaining_blockers"],
    }


def review_status_command(project_dir: Path) -> dict[str, Any]:
    """Return the read-only review status and recomputed release blockers."""

    root, state = _load_project(project_dir)
    return review_engine.review_status_summary(root, state)


def review_limitation_add_command(
    project_dir: Path,
    *,
    text: str,
    decision_id: str | None = None,
    source_issue_id: str | None = None,
    disclosed_in: list[str] | None = None,
) -> dict[str, Any]:
    """Register an active limitation entry that revisions and reports can reference."""

    root, state = _load_project(project_dir)
    with project_lock(root, "review limitation-add"):
        next_state = json.loads(json.dumps(state))
        record = review_engine.register_limitation(
            next_state,
            text=text,
            decision_id=decision_id,
            source_issue_id=source_issue_id,
            disclosed_in=disclosed_in or (),
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="review limitation-add",
            metadata={"limitation_id": record["id"]},
        )
    return {
        "project_dir": str(root),
        "limitation": record,
    }
