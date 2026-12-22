"""Identifier allocation for the v2 project model (design section 3.3).

Identifiers are prefixed by object kind, numbered from one and never reused.
Reuse cannot happen because superseded decisions, plans and artifacts stay in the
state as history: the allocator scans every collection before handing out a
number.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable

ID_PREFIXES: dict[str, str] = {
    "decision": "D",
    "unknown": "U",
    "input": "IN",
    "plan": "PL",
    "artifact": "AR",
    "review": "RV",
    "finding": "F",
    "limitation": "L",
    "run": "RUN",
}

_ID_PATTERN = re.compile(r"^(?P<prefix>[A-Z]+)-(?P<number>\d+)$")


def prefix_for(kind: str) -> str:
    """Return the identifier prefix used by one object kind."""

    try:
        return ID_PREFIXES[kind]
    except KeyError as exc:
        raise KeyError(f"Unknown identifier kind: {kind}") from exc


def format_id(prefix: str, number: int) -> str:
    """Format a prefixed identifier such as AR-001."""

    if number < 1:
        raise ValueError(f"Identifier number must be positive: {number}")
    return f"{prefix}-{number:03d}"


def parse_id(value: str) -> tuple[str, int] | None:
    """Split an identifier into its prefix and number, or return None."""

    match = _ID_PATTERN.match(value)
    if match is None:
        return None
    return match.group("prefix"), int(match.group("number"))


def next_id(kind: str, existing: Iterable[str]) -> str:
    """Return the smallest unused identifier for one object kind."""

    prefix = prefix_for(kind)
    highest = 0
    for value in existing:
        parsed = parse_id(value)
        if parsed is None:
            continue
        candidate_prefix, number = parsed
        if candidate_prefix != prefix:
            continue
        highest = max(highest, number)
    return format_id(prefix, highest + 1)


def new_run_id() -> str:
    """Return a unique run identifier for a single command execution."""

    return f"RUN-{uuid.uuid4().hex[:12]}"
