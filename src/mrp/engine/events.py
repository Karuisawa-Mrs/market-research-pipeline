"""Append-only event log helpers (design section 3.5 steps 7 and 8).

Committed write transactions stage the next event inside the transaction, so
``project.json`` and ``logs/events.jsonl`` always agree on ``last_seq``. The
explicit :func:`append_event` writer is used for checkpoints and for recovery
actions, which are not ordinary commands.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.engine.state import utc_now

TRANSACTION_EVENT = "transaction_committed"


def _next_sequence(state: dict[str, Any], existing: bytes) -> int:
    """Never reuse a sequence number, even if a previous crash split log and state."""

    lines = len(existing.splitlines()) if existing else 0
    return max(int(state["events"]["last_seq"]), lines) + 1


def encode_event(sequence: int, event: dict[str, Any]) -> bytes:
    """Return the encoded JSONLine for one event at the given sequence number."""

    record: dict[str, Any] = {"seq": sequence, "at": utc_now()}
    record.update(event)
    return (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")


def append_event(project_dir: Path, state: dict[str, Any], event: dict[str, Any]) -> int:
    """Append one event to the project event log and bump ``last_seq`` in memory."""

    root = Path(project_dir).resolve()
    path = root / str(state["events"]["log"])
    existing = path.read_bytes() if path.is_file() else b""
    sequence = _next_sequence(state, existing)
    if existing and not existing.endswith(b"\n"):
        existing += b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(existing + encode_event(sequence, event))
    state["events"]["last_seq"] = sequence
    return sequence


def transaction_event(
    *,
    txid: str,
    command: str,
    revision: Any,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build the event body recorded for a committed write transaction."""

    event: dict[str, Any] = {
        "type": TRANSACTION_EVENT,
        "txid": txid,
        "command": command,
        "revision": revision,
    }
    if metadata:
        event["metadata"] = dict(metadata)
    return event


def staged_log_bytes(
    root: Path, relative: str, state: dict[str, Any], event: dict[str, Any]
) -> tuple[int, bytes]:
    """Return the sequence and the full staged log content after appending one event."""

    existing_path = Path(root) / relative
    existing = existing_path.read_bytes() if existing_path.is_file() else b""
    sequence = _next_sequence(state, existing)
    if existing and not existing.endswith(b"\n"):
        existing += b"\n"
    return sequence, existing + encode_event(sequence, event)


__all__ = [
    "TRANSACTION_EVENT",
    "append_event",
    "encode_event",
    "staged_log_bytes",
    "transaction_event",
]
