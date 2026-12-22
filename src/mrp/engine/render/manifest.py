"""Manifest v2 rebuild and layout-release closure for rendered deliverables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.hashing import sha256_bytes
from mrp.domain.ids import new_run_id
from mrp.engine import registry
from mrp.engine.manifest import (
    DOCUMENT_ARTIFACT_KINDS,
    MANIFEST_ARTIFACT_KINDS,
    build_manifest,
    manifest_path,
)
from mrp.engine.outcomes import ArtifactStatus
from mrp.engine.schemas import MANIFEST_SCHEMA, validate_document

__all__ = [
    "check_manifest_document",
    "layout_release_reasons",
    "manifest_bytes",
    "refresh_manifest",
]

_ACTIVE = frozenset({ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value})
_DOC_DELIVERABLES = frozenset(
    {"research_design_docx", "questionnaire_docx", "sampling_fieldwork_docx", "report_docx"}
)


def manifest_bytes(document: dict[str, Any]) -> bytes:
    """Canonical deterministic serialization of one manifest document."""

    return (
        json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")


def _manifest_record(state: dict[str, Any]) -> dict[str, Any] | None:
    manifest_id = state["release"].get("manifest_artifact_id")
    if manifest_id:
        for item in state["artifacts"]:
            if item["id"] == manifest_id and item["kind"] in MANIFEST_ARTIFACT_KINDS:
                return item
    candidates = [
        item for item in state["artifacts"] if item["kind"] in MANIFEST_ARTIFACT_KINDS
    ]
    return candidates[-1] if candidates else None


def refresh_manifest(
    state: dict[str, Any],
    *,
    command: str,
    run_id: str | None = None,
    plan_id: str | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Rebuild manifest v2 from ``state`` and update the single manifest record.

    The manifest file is a derived index at the canonical path
    ``deliverables/manifest.json`` and is reissued in place: its artifact id
    stays stable while the recorded digest and bytes follow the new content.
    The manifest excludes its own artifact record, so no hash cycle arises.
    """

    run = run_id or new_run_id()
    document_deps = [
        item["id"]
        for item in state["artifacts"]
        if item["kind"] in _DOC_DELIVERABLES and item["status"] in _ACTIVE
    ]
    record = _manifest_record(state)
    if record is None:
        record = registry.register_artifact(
            state,
            kind="artifact_manifest",
            relative_path="deliverables/manifest.json",
            sha256=sha256_bytes(b""),
            bytes_count=0,
            command=command,
            plan_id=plan_id,
            app_version=__version__,
            run_id=run,
            depends_on=document_deps,
            status=ArtifactStatus.SUCCEEDED.value,
        )
    record["status"] = ArtifactStatus.SUCCEEDED.value
    record["produced_by"] = {
        "command": command,
        "run_id": run,
        "app_version": __version__,
        "plan_id": plan_id,
    }
    record["depends_on"] = document_deps
    record["invalidated_at"] = None
    record["invalidated_by"] = None
    state["release"]["manifest_artifact_id"] = record["id"]

    document = build_manifest(state)
    validate_document(document, MANIFEST_SCHEMA)
    content = manifest_bytes(document)
    record["sha256"] = sha256_bytes(content)
    record["bytes"] = len(content)
    return content, record


def check_manifest_document(project_dir: Path, state: dict[str, Any]) -> dict[str, Any] | None:
    """Load the registered manifest artifact and validate its schema."""

    manifest_id = state["release"].get("manifest_artifact_id")
    if manifest_id is None:
        return None
    record = next((item for item in state["artifacts"] if item["id"] == manifest_id), None)
    if record is None:
        return None
    path = Path(project_dir).resolve() / record["path"]
    if not path.is_file():
        return None
    document = json.loads(path.read_text(encoding="utf-8"))
    validate_document(document, MANIFEST_SCHEMA)
    return document


def layout_release_reasons(state: dict[str, Any]) -> list[str]:
    """Return layout-acceptance blockers for current primary DOCX deliverables.

    A release is blocked when a primary DOCX has no *current, passed*
    ``layout_report`` bound to its exact artifact id and SHA-256. Re-rendering
    the DOCX invalidates the old report, so this list becomes non-empty again
    until layout-check is rerun.
    """

    reasons: list[str] = []
    primary = set(state["release"].get("primary_deliverable_ids") or [])
    documents = [
        item
        for item in state["artifacts"]
        if item["id"] in primary
        and item["kind"] in _DOC_DELIVERABLES
        and item["status"] in _ACTIVE
    ]
    for document in documents:
        passed = False
        for report in state["artifacts"]:
            if report["kind"] != "layout_report" or report["status"] not in _ACTIVE:
                continue
            validation = report.get("validation") or {}
            if (
                validation.get("passed") is True
                and validation.get("target_ref") == document["id"]
                and validation.get("target_sha256") == document["sha256"]
            ):
                passed = True
                break
        if not passed:
            reasons.append(
                f"交付物 {document['id']}（{document['path']}）缺少绑定当前哈希且通过的 layout_report"
            )
    return reasons


# ``DOCUMENT_ARTIFACT_KINDS`` is re-exported for callers that build custom views.
__all__ += ["DOCUMENT_ARTIFACT_KINDS", "manifest_path"]
