"""Project level engine services: init, resume and validate.

Design sections 3.1, 3.2 and 3.6 define the project shape, the state skeleton
and the integrity closure. This module implements the three entry points that
Step 3 delivers:

* init_project creates the directory shape and the initial state;
* resume_project returns the unified recovery view (design section 4.4);
* validate_project runs the read only full check on a project.

All three are read only apart from init_project, which creates the project
directory and its initial state file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import events, invalidation, transaction
from mrp.engine import manifest as manifest_engine
from mrp.engine.lock import read_lock
from mrp.engine.registry import current_artifacts, gate_status
from mrp.engine.state import (
    LEGACY_STATE_FILE,
    empty_state,
    ensure_project_dirs,
    integrity_report,
    load_state,
    save_state,
    state_path,
    utc_now,
)


def init_project(
    project_dir: Path,
    *,
    title: str,
    mode: str = "full-survey",
    audience_profile: str = "academic",
    runtime_version: str | None = None,
) -> dict[str, Any]:
    """Create a new v2 project directory and its initial state."""

    root = Path(project_dir).resolve()
    if (root / LEGACY_STATE_FILE).is_file():
        raise MrpError(
            ErrorCode.LEGACY_PROJECT_UNSUPPORTED,
            object=str(root),
            reason="目标目录包含 v1 项目状态，v2 拒绝在原地创建",
            fix=[
                "换一个空目录创建 v2 项目",
                "或使用 market-research-pipeline 1.1.0 打开旧项目",
            ],
            details={"legacy_state": LEGACY_STATE_FILE},
        )
    if state_path(root).is_file():
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(state_path(root)),
            reason="目标目录已存在 v2 项目状态文件",
            fix=["使用另一个目录，或先备份后手动移除该目录"],
        )
    if root.exists() and any(root.iterdir()):
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(root),
            reason="目标目录非空，拒绝在其中创建项目",
            fix=["改用一个空目录", "或把已有内容移到别处后再创建"],
        )
    ensure_project_dirs(root)
    state = empty_state(
        title,
        mode,
        audience_profile=audience_profile,
        runtime_version=runtime_version or __version__,
    )
    save_state(root, state)
    return {
        "project_dir": str(root),
        "project_id": state["project_id"],
        "title": state["title"],
        "mode": state["mode"],
        "schema_version": state["schema_version"],
        "revision": state["revision"],
        "directories": sorted(item.name for item in root.iterdir() if item.is_dir()),
    }


def _describe_release(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": state["release"]["status"],
        "release_class": state["release"]["release_class"],
        "primary_deliverable_ids": list(state["release"]["primary_deliverable_ids"]),
        "manifest_artifact_id": state["release"]["manifest_artifact_id"],
        "finalized_at": state["release"]["finalized_at"],
    }


def resume_project(project_dir: Path) -> dict[str, Any]:
    """Return the unified recovery view of a project (design section 4.4)."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    pending = transaction.pending_transactions(root)
    problems = integrity_report(root, state)
    stale_reviews = invalidation.stale_reviews_for_snapshot_change(state)
    gates = gate_status(state)
    interview = state["interview"]
    pending_unknown = None
    for item in interview["unknowns"]:
        if item["id"] == interview["pending_unknown_id"]:
            pending_unknown = item
            break
    invalidated = [
        {
            "ref": item["id"],
            "kind": item["kind"],
            "path": item["path"],
            "cause": (item["invalidated_by"] or {}).get("cause"),
        }
        for item in state["artifacts"]
        if item["status"] == "invalidated"
    ]
    next_actions: list[dict[str, Any]] = []
    if pending:
        next_actions.append(
            {
                "command": "mrp resume --dir " + str(root),
                "reason": "存在未完成事务，需要先恢复",
            }
        )
    if pending_unknown is not None:
        next_actions.append(
            {
                "command": "mrp unknown answer --dir "
                + str(root)
                + " --id "
                + pending_unknown["id"]
                + " --answer-summary 摘要",
                "reason": "有待答关键未知项：" + pending_unknown["question"],
            }
        )
    missing_gates = [gate for gate, item in gates.items() if not item["confirmed"]]
    if missing_gates:
        next_actions.append(
            {
                "command": "mrp gate status --dir " + str(root),
                "reason": "以下门尚未确认：" + "、".join(missing_gates),
            }
        )
    if invalidated:
        next_actions.append(
            {
                "command": "mrp resume --dir " + str(root),
                "reason": "有失效产物需要重跑",
            }
        )
    if problems:
        next_actions.append(
            {
                "command": "mrp validate --dir " + str(root),
                "reason": "存在缺失或被篡改的文件",
            }
        )
    return {
        "project": {
            "project_id": state["project_id"],
            "title": state["title"],
            "mode": state["mode"],
            "audience_profile": state["audience_profile"],
            "revision": state["revision"],
            "runtime_version": state["runtime_version"],
            "updated_at": state["updated_at"],
        },
        "release": _describe_release(state),
        "tracks": state["tracks"],
        "gates": gates,
        "interview": {
            "pending_unknown": pending_unknown,
            "counts": interview["counts"],
            "limits": interview["limits"],
            "limit_hit": interview["limit_hit"],
            "resolved": [
                {
                    "id": item["id"],
                    "gate": item["gate"],
                    "question": item["question"],
                    "status": item["status"],
                    "answer_summary": item["answer_summary"],
                    "satisfied_by": item["satisfied_by"],
                }
                for item in interview["unknowns"]
            ],
        },
        "invalidated_artifacts": invalidated,
        "integrity_problems": problems,
        "stale_reviews": stale_reviews,
        "reviews": [
            {
                "id": item["id"],
                "sequence": item["sequence"],
                "status": item["status"],
                "outcome": item["outcome"],
            }
            for item in state["reviews"]
        ],
        "limitations": [
            {
                "id": item["id"],
                "status": item["status"],
                "disclosed_in": list(item["disclosed_in"]),
            }
            for item in state["limitations"]
        ],
        "pending_transactions": [
            {"txid": item.get("txid"), "phase": item.get("phase")} for item in pending
        ],
        "lock": read_lock(root),
        "next_actions": next_actions,
    }


def validate_project(project_dir: Path) -> dict[str, Any]:
    """Run the read only full check on a project (design section 3.6)."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    problems = integrity_report(root, state)
    problems.extend(manifest_engine.check_manifest_consistency(root, state))
    # 未完成事务意味着磁盘可能处于半提交；只读校验必须报告，恢复交给 mrp resume。
    for journal in transaction.pending_transactions(root):
        problems.append(
            {
                "kind": "transaction",
                "ref": str(journal.get("txid")),
                "problem": "pending_transaction",
                "phase": journal.get("phase"),
            }
        )
    stale_reviews = invalidation.stale_reviews_for_snapshot_change(state)
    stale = [
        {"id": item["id"], "cause": "被审产物哈希与快照不一致"}
        for item in state["reviews"]
        if item["id"] in stale_reviews
    ]
    release_reasons = manifest_engine.stale_release_reasons(state)
    from mrp.engine.render.manifest import layout_release_reasons

    release_reasons.extend(layout_release_reasons(state))
    current = current_artifacts(state)
    return {
        "project_dir": str(root),
        "project_id": state["project_id"],
        "schema_version": state["schema_version"],
        "revision": state["revision"],
        "release_status": state["release"]["status"],
        "inputs": len(state["inputs"]),
        "plans": len(state["plans"]),
        "artifacts": len(state["artifacts"]),
        "current_artifacts": len(current),
        "reviews": len(state["reviews"]),
        "integrity_problems": problems,
        "stale_reviews": stale,
        "release_blockers": release_reasons,
        "ok": not problems and not stale and not release_reasons,
        "checked_at": utc_now(),
    }


def write_event_log(project_dir: Path, state: dict[str, Any], event: dict[str, Any]) -> int:
    """Append one event to the append only event log inside the project."""

    return events.append_event(project_dir, state, event)
