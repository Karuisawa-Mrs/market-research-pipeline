"""The unified recovery view (design section 4.4).

Design section 4.4 asks for one structured page that lets a new session pick
the work up without reading the chat history. The view covers:

* the project basics, the mode, the release status and the current track;
* the validity of the six gates and what each missing gate lacks;
* the pending question, the resolved key unknown items and the skips;
* the invalidated artifacts with their root cause;
* the stale reviews and the limitation disclosure state;
* a machine readable list of the next commands.

The Step 3 resume already returned a part of this. This module completes the
view with the gate blockers, the skipped items, the per-gate unknown counts
and the decision digest binding, and it builds the next_actions list from the
gate model instead of from a fixed wording.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mrp.engine import gates as gate_engine
from mrp.engine import interview as interview_engine
from mrp.engine.state import utc_now

__all__ = ["build_resume_view", "next_actions_for"]


def _describe_release(state: dict[str, Any]) -> dict[str, Any]:
    """Return the release block of the state."""

    return {
        "status": state["release"]["status"],
        "release_class": state["release"]["release_class"],
        "primary_deliverable_ids": list(state["release"]["primary_deliverable_ids"]),
        "manifest_artifact_id": state["release"]["manifest_artifact_id"],
        "finalized_at": state["release"]["finalized_at"],
        "release_decision_id": state["release"]["release_decision_id"],
    }


def _unknown_view(state: dict[str, Any]) -> dict[str, Any]:
    """Return the interview part of the recovery view."""

    interview = state["interview"]
    pending = interview_engine.pending_unknown(state)
    resolved = [
        {
            "id": item["id"],
            "gate": item["gate"],
            "question": item["question"],
            "why_it_matters": item["why_it_matters"],
            "blocking": item["blocking"],
            "status": item["status"],
            "answer_summary": item["answer_summary"],
            "satisfied_by": item["satisfied_by"],
            "evidence_refs": list(item["evidence_refs"]),
            "resolved_at": item["resolved_at"],
        }
        for item in interview["unknowns"]
        if item["status"] == "resolved"
    ]
    waived = [
        {
            "id": item["id"],
            "gate": item["gate"],
            "question": item["question"],
            "why_it_matters": item["why_it_matters"],
            "blocking": item["blocking"],
            "reason": item["answer_summary"],
            "resolved_at": item["resolved_at"],
        }
        for item in interview["unknowns"]
        if item["status"] == "waived"
    ]
    return {
        "pending_unknown": pending,
        "counts": dict(interview["counts"]),
        "limits": dict(interview["limits"]),
        "limit_hit": interview["limit_hit"],
        "resolved": resolved,
        "waived": waived,
        "open_count": sum(
            1 for item in interview["unknowns"] if item["status"] == "open"
        ),
        "open_blocking_count": sum(
            1
            for item in interview["unknowns"]
            if item["status"] == "open" and item["blocking"]
        ),
    }


def next_actions_for(
    state: dict[str, Any],
    *,
    project_dir: Path,
    pending_transactions: list[dict[str, Any]],
    integrity_problems: list[dict[str, Any]],
    invalidated: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return the machine readable list of the next commands.

    Every entry carries the command, the reason and the precondition that
    must hold before the command may run.
    """

    root = str(Path(project_dir).resolve())
    actions: list[dict[str, Any]] = []
    if pending_transactions:
        actions.append(
            {
                "command": "mrp resume --dir " + root,
                "reason": "存在未完成事务，需要先恢复",
                "precondition": "无",
                "blocked": True,
            }
        )
    interview = state["interview"]
    pending = interview_engine.pending_unknown(state)
    if pending is not None:
        actions.append(
            {
                "command": "mrp unknown answer --dir "
                + root
                + " --id "
                + pending["id"]
                + " --answer-summary <摘要>",
                "reason": "有待答关键未知项：" + pending["question"],
                "precondition": "该未知项仍为 open",
                "blocked": True,
            }
        )
    gates = gate_engine.gate_status(state)
    for gate, item in gates.items():
        if item["valid"]:
            continue
        actions.append(
            {
                "command": "mrp gate confirm --dir "
                + root
                + " --gate "
                + gate
                + " --decision-file <json>",
                "reason": "门 "
                + gate
                + " 尚未有效："
                + (str(item["blockers"][0]["reason"]) if item["blockers"] else "缺决策记录"),
                "precondition": "上游门 "
                + str(item["depends_on"])
                + " 已有效"
                if item["depends_on"]
                else "无",
                "blocked": bool(item["depends_on"]),
            }
        )
    if invalidated:
        actions.append(
            {
                "command": "mrp resume --dir " + root,
                "reason": "有失效产物需要按根因重跑",
                "precondition": "先解决上游决策或数据变化",
                "blocked": False,
            }
        )
    if integrity_problems:
        actions.append(
            {
                "command": "mrp validate --dir " + root,
                "reason": "存在缺失或被篡改的文件",
                "precondition": "从备份恢复文件后重跑",
                "blocked": True,
            }
        )
    if interview["limit_hit"]:
        actions.append(
            {
                "command": "mrp resume --dir " + root,
                "reason": "访谈已达轮次上限，需用户决定扩限或收束",
                "precondition": "用户显式决定",
                "blocked": True,
            }
        )
    return actions


def build_resume_view(
    state: dict[str, Any],
    *,
    project_dir: Path,
    pending_transactions: list[dict[str, Any]],
    integrity_problems: list[dict[str, Any]],
    stale_reviews: list[dict[str, Any]],
    lock: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return the complete recovery view of a project.

    The function is pure: it reads the state and the registries and returns
    the view. Every write path goes through the transaction engine.
    """

    root = Path(project_dir).resolve()
    gates = gate_engine.gate_status(state)
    invalidated = [
        {
            "ref": item["id"],
            "kind": item["kind"],
            "path": item["path"],
            "cause": (item["invalidated_by"] or {}).get("cause"),
            "cause_ref": (item["invalidated_by"] or {}).get("cause_ref"),
            "invalidated_at": item["invalidated_at"],
        }
        for item in state["artifacts"]
        if item["status"] == "invalidated"
    ]
    actions = next_actions_for(
        state,
        project_dir=root,
        pending_transactions=pending_transactions,
        integrity_problems=integrity_problems,
        invalidated=invalidated,
    )
    return {
        "project": {
            "project_id": state["project_id"],
            "title": state["title"],
            "mode": state["mode"],
            "mode_history": list(state["mode_history"]),
            "audience_profile": state["audience_profile"],
            "revision": state["revision"],
            "runtime_version": state["runtime_version"],
            "updated_at": state["updated_at"],
            "project_dir": str(root),
        },
        "release": _describe_release(state),
        "tracks": state["tracks"],
        "gates": gates,
        "gate_matrix": gate_engine.MACHINE_ENFORCEMENT,
        "interview": _unknown_view(state),
        "decisions": [
            {
                "id": item["id"],
                "gate": item["gate"],
                "topic": item["topic"],
                "status": item["status"],
                "confirmed_at": item["confirmation"]["confirmed_at"],
                "digest": gate_engine.decision_digest(item),
            }
            for item in state["decisions"]
        ],
        "plans": [
            {
                "id": item["id"],
                "type": item["type"],
                "version": item["version"],
                "status": item["status"],
                "decision_id": item["decision_id"],
                "path": item["path"],
            }
            for item in state["plans"]
        ],
        "invalidated_artifacts": invalidated,
        "integrity_problems": integrity_problems,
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
            {"txid": item.get("txid"), "phase": item.get("phase")}
            for item in pending_transactions
        ],
        "lock": lock,
        "next_actions": actions,
        "generated_at": utc_now(),
    }
