"""Artifact and release status vocabulary for the v2 engine.

domain/outcomes.py aggregates per-method execution statuses. The engine adds the
project level statuses the state model needs: an artifact may be invalidated by
the dependency graph or superseded by a newer version, and a release that was
verified or finalized falls back when the artifacts it depends on change.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from mrp.domain.outcomes import ExecutionStatus, classify_statuses, normalize_status

__all__ = [
    "ArtifactStatus",
    "CURRENT_ARTIFACT_STATUSES",
    "ExecutionStatus",
    "ReleaseStatus",
    "artifact_status_for_run",
    "classify_statuses",
    "is_current_artifact",
    "normalize_status",
    "release_status_after_invalidation",
]


class ArtifactStatus(StrEnum):
    """Status of one registered artifact."""

    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    INVALIDATED = "invalidated"
    SUPERSEDED = "superseded"


class ReleaseStatus(StrEnum):
    """Status of the release block inside the project state."""

    DRAFT = "draft"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    VERIFIED = "verified"
    FINALIZED = "finalized"
    BLOCKED = "blocked"


CURRENT_ARTIFACT_STATUSES = frozenset(
    {ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value}
)


def artifact_status_for_run(statuses: Iterable[str]) -> str:
    """Aggregate per-method execution statuses into an artifact status."""

    return classify_statuses(statuses)


def is_current_artifact(status: str) -> bool:
    """Return whether an artifact still belongs to the current valid set."""

    return str(status) in CURRENT_ARTIFACT_STATUSES


def release_status_after_invalidation(status: str) -> str:
    """Return the release status after the dependency graph invalidated a file."""

    current = str(status)
    if current in {ReleaseStatus.VERIFIED.value, ReleaseStatus.FINALIZED.value}:
        return ReleaseStatus.IN_PROGRESS.value
    if current == ReleaseStatus.DRAFT.value:
        return ReleaseStatus.IN_PROGRESS.value
    return current
