"""Registries for decisions, inputs, plans and artifacts (design section 3.3).

Each registry allocates stable identifiers, records the SHA-256 of the file it
registers, and never rewrites history: a superseded record stays in the state
with its status changed and the new record points back at it through
supersedes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_file
from mrp.domain.ids import new_run_id, next_id
from mrp.engine.outcomes import ArtifactStatus
from mrp.engine.state import utc_now

GATE_ORDER: tuple[str, ...] = (
    "purpose",
    "design",
    "data",
    "method",
    "inference",
    "release",
)

_PLAN_VERSION_PATTERN = re.compile(r"-v(?P<version>\d+)\.json$")


def plan_version_from_path(path: str) -> int:
    """Return the plan version encoded in a plan file name."""

    match = _PLAN_VERSION_PATTERN.search(path)
    if match is None:
        return 1
    return int(match.group("version"))


def plan_file_name(plan_id: str, plan_type: str, version: int) -> str:
    """Return the immutable plan file name for one plan version."""

    return plan_id + "-" + plan_type + "-v" + str(version) + ".json"


def register_decision(
    state: dict[str, Any],
    *,
    gate: str,
    topic: str,
    decision: str,
    rationale: str,
    evidence_refs: Iterable[dict[str, Any]] = (),
    depends_on: Iterable[str] = (),
    confirmed_at: str | None = None,
    channel: str = "chat",
    supersedes: str | None = None,
) -> dict[str, Any]:
    """Append a decision record and return it."""

    if gate not in GATE_ORDER:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="gate",
            reason="未知的门：" + str(gate),
            fix=["使用下列门之一：" + "、".join(GATE_ORDER)],
        )
    if not decision.strip() or not rationale.strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="decision",
            reason="决策内容与理由都不能为空",
            fix=["补齐决定与理由后重新登记"],
        )
    decision_id = next_id("decision", [item["id"] for item in state["decisions"]])
    record = {
        "id": decision_id,
        "gate": gate,
        "topic": topic or gate,
        "decision": decision,
        "rationale": rationale,
        "evidence_refs": [dict(item) for item in evidence_refs],
        "depends_on": list(depends_on),
        "confirmation": {
            "confirmed_by": "user",
            "confirmed_at": confirmed_at or utc_now(),
            "channel": channel,
        },
        "status": "active",
        "supersedes": supersedes,
        "superseded_by": None,
    }
    if supersedes:
        for existing in state["decisions"]:
            if existing["id"] == supersedes:
                existing["status"] = "superseded"
                existing["superseded_by"] = decision_id
    state["decisions"].append(record)
    return record


def register_input(
    state: dict[str, Any],
    *,
    project_dir: Path,
    relative_path: str,
    kind: str,
    origin: str,
    row_marker_verified: bool = False,
    simulation_audit_id: str | None = None,
    sha256: str | None = None,
    bytes_count: int | None = None,
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register an immutable input file and return the record.

    The digest is read from the file when it already exists. A caller that
    stages the file inside the transaction (the simulation and quality
    commands write the dataset and the state in one commit) passes the digest
    and the byte count explicitly, because the file is not on disk yet.
    """

    if origin not in ("real", "simulated", "unknown"):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--origin",
            reason="未知的输入来源：" + str(origin),
            fix=["使用 real、simulated 或 unknown"],
        )
    absolute = Path(project_dir).resolve() / relative_path
    if sha256 is None:
        if not absolute.is_file():
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=relative_path,
                reason="输入文件不存在：" + relative_path,
                fix=["先确认输入路径，或用 mrp inspect 复制到 inputs/ 后再登记"],
            )
        digest = sha256_file(absolute)
        size = absolute.stat().st_size
    else:
        digest = sha256
        size = bytes_count if bytes_count is not None else 0
    input_id = next_id("input", [item["id"] for item in state["inputs"]])
    record = {
        "id": input_id,
        "path": relative_path,
        "sha256": digest,
        "bytes": size,
        "kind": kind,
        "origin": origin,
        "row_marker_verified": row_marker_verified,
        "simulation_audit_id": simulation_audit_id,
        "registered_at": utc_now(),
    }
    if provenance is not None:
        record["provenance"] = dict(provenance)
    state["inputs"].append(record)
    return record


def register_plan(
    state: dict[str, Any],
    *,
    plan_type: str,
    relative_path: str,
    sha256: str,
    version: int,
    decision_id: str | None = None,
    supersedes: str | None = None,
) -> dict[str, Any]:
    """Register a plan version and return the record."""

    plan_id = next_id("plan", [item["id"] for item in state["plans"]])
    record = {
        "id": plan_id,
        "type": plan_type,
        "version": version,
        "path": relative_path,
        "sha256": sha256,
        "status": "proposed",
        "decision_id": decision_id,
        "decision_digest": None,
        "submitted_at": utc_now(),
        "confirmed_at": None,
        "supersedes": supersedes,
    }
    if supersedes:
        for existing in state["plans"]:
            if existing["id"] == supersedes:
                existing["status"] = "superseded"
    state["plans"].append(record)
    return record


def confirm_plan(
    state: dict[str, Any],
    plan_id: str,
    *,
    decision_id: str,
    confirmed_at: str | None = None,
) -> dict[str, Any]:
    """Bind a proposed plan to a confirmed decision and mark it confirmed."""

    for plan in state["plans"]:
        if plan["id"] != plan_id:
            continue
        if plan["status"] != "proposed":
            raise MrpError(
                ErrorCode.PLAN_STALE,
                object=plan_id,
                reason="计划状态为 " + plan["status"] + "，不能重复确认",
                fix=["提交新版本计划并重新确认"],
            )
        decisions = {item["id"]: item for item in state["decisions"]}
        decision = decisions.get(decision_id)
        if decision is None:
            raise MrpError(
                ErrorCode.GATE_NOT_CONFIRMED,
                object=decision_id,
                reason="确认计划引用的决策不存在：" + str(decision_id),
                fix=["先登记并确认一条门决策记录"],
            )
        if decision["status"] != "active":
            raise MrpError(
                ErrorCode.GATE_NOT_CONFIRMED,
                object=decision_id,
                reason="确认计划引用的决策不是 active 状态：" + decision["status"],
                fix=["改用一条 active 的决策记录，或重新确认被替代的决策"],
            )
        plan["status"] = "confirmed"
        plan["decision_id"] = decision_id
        plan["confirmed_at"] = confirmed_at or utc_now()
        return plan
    raise MrpError(
        ErrorCode.FILE_NOT_FOUND,
        object=plan_id,
        reason="计划不存在：" + plan_id,
        fix=["运行 mrp plan list 查看已登记的计划"],
    )


def register_artifact(
    state: dict[str, Any],
    *,
    kind: str,
    relative_path: str,
    sha256: str,
    bytes_count: int,
    command: str,
    plan_id: str | None = None,
    app_version: str | None = None,
    run_id: str | None = None,
    inputs: Iterable[dict[str, str]] = (),
    depends_on: Iterable[str] = (),
    provenance: dict[str, Any] | None = None,
    supersedes: str | None = None,
    status: str = ArtifactStatus.SUCCEEDED.value,
    validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register a produced artifact and return the record.

    ``validation`` optionally carries bounded render/layout metrics that the
    manifest v2 exposes for DOCX and layout_report artifacts; older callers
    omit it and the optional field is not written.
    """

    artifact_id = next_id("artifact", [item["id"] for item in state["artifacts"]])
    record = {
        "id": artifact_id,
        "kind": kind,
        "path": relative_path,
        "sha256": sha256,
        "bytes": bytes_count,
        "status": status,
        "produced_by": {
            "command": command,
            "run_id": run_id or new_run_id(),
            "app_version": app_version or __version__,
            "plan_id": plan_id,
        },
        "inputs": [dict(item) for item in inputs],
        "depends_on": list(depends_on),
        "provenance": provenance
        or {"track": "none", "origin": None, "chain": []},
        "supersedes": supersedes,
        "created_at": utc_now(),
        "invalidated_at": None,
        "invalidated_by": None,
    }
    if validation is not None:
        record["validation"] = dict(validation)
    if supersedes:
        for existing in state["artifacts"]:
            if existing["id"] == supersedes:
                existing["status"] = ArtifactStatus.SUPERSEDED.value
    state["artifacts"].append(record)
    return record


def current_artifacts(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the artifacts that still belong to the current valid set."""

    return [
        item
        for item in state["artifacts"]
        if item["status"]
        in (ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value)
    ]


def find_artifact(state: dict[str, Any], artifact_id: str) -> dict[str, Any] | None:
    """Return one artifact record by id."""

    for item in state["artifacts"]:
        if item["id"] == artifact_id:
            return item
    return None


def find_plan(state: dict[str, Any], plan_id: str) -> dict[str, Any] | None:
    """Return one plan record by id."""

    for item in state["plans"]:
        if item["id"] == plan_id:
            return item
    return None


def find_decision(state: dict[str, Any], decision_id: str) -> dict[str, Any] | None:
    """Return one decision record by id."""

    for item in state["decisions"]:
        if item["id"] == decision_id:
            return item
    return None


def active_decisions(state: dict[str, Any], gate: str | None = None) -> list[dict[str, Any]]:
    """Return the active decision records, optionally filtered by gate."""

    return [
        item
        for item in state["decisions"]
        if item["status"] == "active" and (gate is None or item["gate"] == gate)
    ]


def gate_status(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the confirmation status of every gate."""

    status: dict[str, dict[str, Any]] = {}
    for gate in GATE_ORDER:
        records = active_decisions(state, gate)
        status[gate] = {
            "confirmed": bool(records),
            "decision_ids": [item["id"] for item in records],
            "confirmed_at": records[-1]["confirmation"]["confirmed_at"] if records else None,
        }
    return status
