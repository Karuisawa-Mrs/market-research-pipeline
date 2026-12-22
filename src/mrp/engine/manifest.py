"""Manifest construction and the integrity closure (design section 3.6).

The manifest is rebuilt by the render and finalize steps and registered as an
artifact. It binds artifact and plan hashes, review ids and outcomes, subject
snapshots, limitation disclosure, the software version, the data track and the
provenance chain. The manifest hash itself is recorded in the state.

The same read only checks run for validate and for finalize, so a finalized
project is never skipped by validate.
"""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.hashing import sha256_file
from mrp.engine.schemas import MANIFEST_SCHEMA, validate_document

MANIFEST_ARTIFACT_KINDS = frozenset({"artifact_manifest", "manifest"})
DOCUMENT_ARTIFACT_KINDS = frozenset(
    {
        "research_design_source",
        "research_design_docx",
        "questionnaire_data_dictionary",
        "questionnaire_docx",
        "sampling_fieldwork_source",
        "sampling_fieldwork_docx",
        "report_docx",
        "layout_report",
    }
)
_DELIVERABLE_DOC_KINDS = frozenset(
    {
        "research_design_docx",
        "questionnaire_docx",
        "sampling_fieldwork_docx",
        "report_docx",
    }
)


def _optional_software(state: dict[str, Any]) -> dict[str, str]:
    extras: dict[str, str] = {}
    for item in state["artifacts"]:
        validation = item.get("validation") or {}
        if not isinstance(validation, dict):
            continue
        if validation.get("pandoc_version") and "pandoc" not in extras:
            extras["pandoc"] = str(validation["pandoc_version"])
        if validation.get("python_docx_version") and "python_docx" not in extras:
            extras["python_docx"] = str(validation["python_docx_version"])
    return extras


def build_manifest(state: dict[str, Any]) -> dict[str, Any]:
    """Build the manifest v2 document from the current state.

    The manifest artifact records itself are excluded from ``artifacts`` to
    avoid a self-referential hash; rendered documents carry their structural
    validation metrics and layout reports carry their DOCX binding.
    """

    documents = [
        {
            "ref": item["id"],
            "kind": item["kind"],
            "path": item["path"],
            "sha256": item["sha256"],
            "bytes": item["bytes"],
            "validation": item.get("validation"),
        }
        for item in state["artifacts"]
        if item["kind"] in _DELIVERABLE_DOC_KINDS
        and item["status"] in ("succeeded", "partial")
    ]
    layout_reports = []
    for item in state["artifacts"]:
        if item["kind"] != "layout_report" or item["status"] in ("superseded", "invalidated"):
            continue
        validation = item.get("validation") or {}
        layout_reports.append(
            {
                "ref": item["id"],
                "path": item["path"],
                "sha256": item["sha256"],
                "status": item["status"],
                "passed": bool(validation.get("passed", False)),
                "target_ref": validation.get("target_ref"),
                "target_sha256": validation.get("target_sha256"),
                "tools": dict(validation.get("tools") or {}),
            }
        )

    manifest = {
        "schema_version": "2.0",
        "generated_at": state["updated_at"],
        "project_id": state["project_id"],
        "title": state["title"],
        "runtime_version": state["runtime_version"],
        "release_class": state["release"]["release_class"],
        "release_status": state["release"]["status"],
        "tracks": {
            "mode": state["tracks"]["mode"],
            "analysis": state["tracks"]["analysis"],
            "rehearsal": state["tracks"]["rehearsal"],
        },
        "deliverables": [
            {
                "ref": item["id"],
                "path": item["path"],
                "sha256": item["sha256"],
                "bytes": item["bytes"],
                "kind": item["kind"],
            }
            for item in state["artifacts"]
            if item["id"] in state["release"]["primary_deliverable_ids"]
            and item["status"] in ("succeeded", "partial")
        ],
        "artifacts": [
            {
                "ref": item["id"],
                "kind": item["kind"],
                "path": item["path"],
                "sha256": item["sha256"],
                "status": item["status"],
                "provenance": item["provenance"],
            }
            for item in state["artifacts"]
            if item["kind"] not in MANIFEST_ARTIFACT_KINDS
        ],
        "inputs": [
            {
                "ref": item["id"],
                "path": item["path"],
                "sha256": item["sha256"],
                "origin": item["origin"],
            }
            for item in state["inputs"]
        ],
        "plans": [
            {
                "ref": item["id"],
                "type": item["type"],
                "version": item["version"],
                "path": item["path"],
                "sha256": item["sha256"],
                "status": item["status"],
            }
            for item in state["plans"]
        ],
        "decisions": [
            {
                "ref": item["id"],
                "gate": item["gate"],
                "status": item["status"],
                "confirmed_at": item["confirmation"]["confirmed_at"],
            }
            for item in state["decisions"]
        ],
        "reviews": [
            {
                "ref": item["id"],
                "sequence": item["sequence"],
                "outcome": item["outcome"],
                "status": item["status"],
                "snapshot_sha256": item["subject"]["snapshot_sha256"],
            }
            for item in state["reviews"]
        ],
        "revisions": [
            {
                "review_id": item["review_id"],
                "path": item["path"],
                "sha256": item["sha256"],
                "completed_at": item["completed_at"],
            }
            for item in state["revisions"]
        ],
        "limitations": [
            {
                "ref": item["id"],
                "text": item["text"],
                "status": item["status"],
                "disclosed_in": list(item["disclosed_in"]),
            }
            for item in state["limitations"]
        ],
        "documents": documents,
        "layout_reports": layout_reports,
        "software": {
            "runtime_version": __version__,
            "python": platform.python_version(),
            "platform": sys.platform,
            **_optional_software(state),
        },
    }
    validate_document(manifest, MANIFEST_SCHEMA)
    return manifest


def manifest_path(project_dir: Path) -> Path:
    """Return the canonical manifest path inside the deliverables directory."""

    return Path(project_dir).resolve() / "deliverables" / "manifest.json"


def check_manifest_consistency(
    project_dir: Path,
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    """Compare the manifest artifact with the state and the files on disk.

    Every problem is reported; nothing is repaired silently.
    """

    root = Path(project_dir).resolve()
    problems: list[dict[str, Any]] = []
    manifest_id = state["release"]["manifest_artifact_id"]
    if manifest_id is None:
        return problems
    records = [item for item in state["artifacts"] if item["id"] == manifest_id]
    if not records:
        problems.append(
            {
                "kind": "manifest",
                "ref": manifest_id,
                "problem": "manifest_artifact_id 指向的产物不在状态中",
            }
        )
        return problems
    record = records[0]
    path = root / record["path"]
    if not path.is_file():
        problems.append(
            {"kind": "manifest", "ref": manifest_id, "problem": "missing", "path": record["path"]}
        )
        return problems
    actual = sha256_file(path)
    if actual != record["sha256"]:
        problems.append(
            {
                "kind": "manifest",
                "ref": manifest_id,
                "problem": "tampered",
                "path": record["path"],
                "expected_sha256": record["sha256"],
                "actual_sha256": actual,
            }
        )
        return problems
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        problems.append(
            {"kind": "manifest", "ref": manifest_id, "problem": "invalid_json", "path": record["path"]}
        )
        return problems
    expected = build_manifest(state)
    # ``software`` records the environment that produced the immutable
    # manifest. Reopening a finalized project under another Python, operating
    # system or renderer is legitimate; its recorded origin metadata is
    # checked structurally, not required to equal today's interpreter. Any
    # change to the registered bytes is still caught by the hash check above.
    stored_software = stored.get("software") if isinstance(stored, dict) else None
    allowed_software_keys = {"runtime_version", "python", "platform", "pandoc", "python_docx"}
    software_structurally_valid = (
        isinstance(stored_software, dict)
        and set(stored_software) <= allowed_software_keys
        and isinstance(stored_software.get("runtime_version"), str)
        and bool(stored_software["runtime_version"].strip())
        and all(isinstance(value, str) for value in stored_software.values())
    )
    if stored != expected:
        changed = sorted(
            key
            for key in set(expected) | set(stored if isinstance(stored, dict) else {})
            if key != "software"
            and (not isinstance(stored, dict) or expected.get(key) != stored.get(key))
        )
        if not software_structurally_valid:
            changed.append("software")
    else:
        changed = []
    if changed or not software_structurally_valid:
        problems.append(
            {
                "kind": "manifest",
                "ref": manifest_id,
                "problem": "inconsistent",
                "path": record["path"],
                "fields": changed,
            }
        )
    return problems


def stale_release_reasons(state: dict[str, Any]) -> list[str]:
    """Return the reasons why the project is not releasable yet."""

    reasons: list[str] = []
    if state["release"]["status"] in ("draft", "in_progress"):
        reasons.append("项目尚未进入评审或定稿阶段")
    stale = [item["id"] for item in state["reviews"] if item["status"] == "stale"]
    if stale:
        reasons.append("存在 stale 评审：" + "、".join(stale))
    open_reviews = [
        item["id"] for item in state["reviews"] if item["status"] == "open"
    ]
    if open_reviews:
        reasons.append("存在未完成评审：" + "、".join(open_reviews))
    changed = [
        item["id"]
        for item in state["reviews"]
        if item["status"] != "superseded"
        and item["outcome"] in ("changes_required", "reopened")
    ]
    if changed:
        reasons.append("存在要求修改或重开的评审：" + "、".join(changed))
    if not state["release"]["primary_deliverable_ids"]:
        reasons.append("尚未登记主交付物")
    if state["release"]["manifest_artifact_id"] is None:
        reasons.append("尚未登记 manifest 产物")
    active = [
        item
        for item in state["limitations"]
        if item["status"] == "active" and not item["disclosed_in"]
    ]
    if active:
        reasons.append(
            "存在未披露的限制项：" + "、".join(item["id"] for item in active)
        )
    return reasons
