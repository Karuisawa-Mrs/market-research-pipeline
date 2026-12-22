"""Hashing helpers for files and canonical JSON snapshots (design section 3.3).

Files are hashed with SHA-256 over their bytes. Review subjects and report model
snapshots are hashed over canonical JSON: sorted keys, UTF-8 text and no
ambiguous whitespace, so that the same content always produces the same digest.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

_CHUNK_SIZE = 1024 * 1024


def sha256_bytes(data: bytes) -> str:
    """Return the SHA-256 digest of a byte string."""

    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file, read in bounded chunks."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(payload: Any) -> str:
    """Render a JSON serialisable payload in canonical form."""

    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def canonical_sha256(payload: Any) -> str:
    """Return the SHA-256 digest of the canonical JSON form of a payload."""

    return sha256_bytes(canonical_json(payload).encode("utf-8"))


def subject_snapshot_sha256(entries: Iterable[Mapping[str, str]]) -> str:
    """Return the snapshot digest of a review subject (artifact id plus hash)."""

    normalized = sorted(
        (
            {"ref": str(entry.get("ref", "")), "sha256": str(entry.get("sha256", ""))}
            for entry in entries
        ),
        key=lambda item: (item["ref"], item["sha256"]),
    )
    return canonical_sha256(normalized)
