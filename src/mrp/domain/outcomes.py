"""Execution status vocabulary compatible with fix-batch1 outcomes.py.

fix-batch1 used the tokens ok/succeeded/partial/failed. The v2 result contract
uses succeeded/partial/failed, while ok remains accepted as an alias so the
existing aggregation semantics migrate without behavior change.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum


class ExecutionStatus(StrEnum):
    """Canonical status values for algorithm and run results."""

    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


SUCCESS_STATUSES = frozenset({"ok", "succeeded"})
RESULT_STATUSES = ("succeeded", "partial", "failed")
KNOWN_STATUSES = frozenset({"ok", "succeeded", "partial", "failed"})


def normalize_status(status: str | ExecutionStatus) -> str:
    """Normalize ok/succeeded/partial/failed to the v2 result status vocabulary."""

    value = status.value if isinstance(status, ExecutionStatus) else str(status)
    if value in SUCCESS_STATUSES:
        return ExecutionStatus.SUCCEEDED.value
    if value in {ExecutionStatus.PARTIAL.value, ExecutionStatus.FAILED.value}:
        return value
    raise ValueError(f"Unknown execution status: {status!r}")


def classify_statuses(statuses: Iterable[str]) -> str:
    """Aggregate per-method statuses exactly like fix-batch1 outcomes.py."""

    values = list(statuses)
    if not values:
        return "failed"
    succeeded = sum(1 for status in values if status in SUCCESS_STATUSES)
    if succeeded == len(values):
        return "succeeded"
    if succeeded == 0:
        return "failed"
    return "partial"
