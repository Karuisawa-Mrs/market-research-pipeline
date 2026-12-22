"""Engine level implementations of the Step 3 and Step 4 commands.

Design section 12.2 assigns Step 3 the commands "mrp init", the structural
"mrp resume" and "mrp validate --dir". The command modules under src/mrp/cli
are owned by the CLI layer, so the behaviour lives here and the CLI layer only
parses arguments and wraps the result into an envelope.

Each function returns a plain dictionary so that the CLI layer stays a thin
adapter, and so that the engine can be exercised directly from tests without
starting a subprocess.

Step 4 adds the gate, unknown, plan and mode commands. They follow the same
rule: the command behaviour lives in the engine, the CLI layer only parses
arguments and wraps the result.

Step 5 moves this module into the commands package and adds the data
commands in the sibling module data.py. The package re-exports both, so the
public surface of mrp.engine.commands is unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import events, invalidation, transaction
from mrp.engine import gates as gate_engine
from mrp.engine import interview as interview_engine
from mrp.engine import mode as mode_engine
from mrp.engine import plans as plan_engine
from mrp.engine import project as project_service
from mrp.engine import resume as resume_engine
from mrp.engine.lock import lock_holder_state, project_lock, read_lock, reclaim_stale_lock
from mrp.engine.state import (
    integrity_report,
    load_state,
    save_state,
    utc_now,
)


def _load_project(project_dir: Path) -> tuple[Path, dict[str, Any]]:
    """Load the state of a project and return the root and the state."""

    root = Path(project_dir).resolve()
    return root, load_state(root)


def _read_decision_file(path: Path) -> dict[str, Any]:
    """Read one decision document and convert failures into structured errors."""

    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(path),
            reason="决策文件不存在：" + str(path),
            fix=["确认 --decision-file 路径，或先创建该 JSON 文件"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(path),
            reason="无法读取决策文件：" + str(exc),
            fix=["检查文件权限后重试"],
        ) from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(path),
            reason="决策文件不是合法 JSON：" + str(exc),
            fix=["修正 JSON 语法后重试"],
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    if not isinstance(document, dict):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=str(path),
            reason="决策文件必须是 JSON 对象",
            fix=["把决策写成一个 JSON 对象"],
        )
    return document


def gate_status_command(project_dir: Path, *, gate: str | None = None) -> dict[str, Any]:
    """Return the validity overview of the six gates.

    The overview is derived from the decision records; it is not a second
    source of truth.
    """

    root, state = _load_project(project_dir)
    status = gate_engine.gate_status(state)
    selected = status if gate is None else {gate: status[gate]}
    return {
        "project_dir": str(root),
        "gates": selected,
        "matrix": gate_engine.MACHINE_ENFORCEMENT,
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
            if gate is None or item["gate"] == gate
        ],
    }


def gate_confirm_command(
    project_dir: Path,
    *,
    gate: str,
    decision_file: Path,
) -> dict[str, Any]:
    """Record one confirmed decision for a gate.

    The decision file carries the decision text, the rationale and the
    evidence references. The write goes through the transaction engine, so a
    failure leaves the state untouched.
    """

    root, state = _load_project(project_dir)
    document = _read_decision_file(Path(decision_file))
    with project_lock(root, "gate confirm"):
        next_state = json.loads(json.dumps(state))
        rationale = document.get("rationale")
        if rationale is None:
            rationale = document.get("reason", "")
        record = gate_engine.record_decision(
            next_state,
            gate=gate,
            topic=str(document.get("topic", gate)),
            decision=str(document.get("decision", "")),
            rationale=str(rationale),
            evidence_refs=list(document.get("evidence_refs", [])),
            depends_on=list(document.get("depends_on", [])),
            confirmed_at=document.get("confirmed_at"),
            channel=str(document.get("channel", "cli")),
            supersedes=document.get("supersedes"),
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="gate confirm",
            metadata={"gate": gate, "decision_id": record["id"]},
        )
    return {
        "project_dir": str(root),
        "gate": gate,
        "decision": record,
        "digest": gate_engine.decision_digest(record),
        "gates": gate_engine.gate_status(next_state),
    }


def unknown_list_command(
    project_dir: Path, *, gate: str | None = None
) -> dict[str, Any]:
    """List the key unknown items of a project."""

    root, state = _load_project(project_dir)
    return {
        "project_dir": str(root),
        "unknowns": interview_engine.list_unknowns(state, gate=gate),
        "pending_unknown": interview_engine.pending_unknown(state),
        "counts": interview_engine.unknown_counts(state),
        "limits": interview_engine.unknown_limits(state),
        "limit_hit": state["interview"]["limit_hit"],
    }


def unknown_open_command(
    project_dir: Path,
    *,
    gate: str,
    question: str,
    why: str,
    blocking: bool = True,
) -> dict[str, Any]:
    """Register one open key unknown item."""

    root, state = _load_project(project_dir)
    with project_lock(root, "unknown open"):
        next_state = json.loads(json.dumps(state))
        try:
            record = interview_engine.open_unknown(
                next_state,
                gate=gate,
                question=question,
                why_it_matters=why,
                blocking=blocking,
            )
        except MrpError:
            blocked = interview_engine.limit_reached_reason(state, gate)
            if blocked is not None:
                next_state["interview"]["limit_hit"] = True
                next_state["revision"] = int(next_state["revision"]) + 1
                next_state["updated_at"] = utc_now()
                transaction.run_transaction(
                    root,
                    state,
                    [],
                    next_state,
                    command="unknown open",
                    metadata={"gate": gate, "limit_hit": True},
                )
            raise
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="unknown open",
            metadata={"unknown_id": record["id"], "gate": gate},
        )
    return {
        "project_dir": str(root),
        "unknown": record,
        "pending_unknown": interview_engine.pending_unknown(next_state),
        "limits": interview_engine.unknown_limits(next_state),
        "limit_hit": next_state["interview"]["limit_hit"],
    }


def unknown_answer_command(
    project_dir: Path,
    *,
    unknown_id: str,
    answer_summary: str,
    evidence_refs: list[dict[str, Any]] | None = None,
    satisfied_by: str | None = None,
) -> dict[str, Any]:
    """Close one key unknown item with an answer or with existing material."""

    root, state = _load_project(project_dir)
    with project_lock(root, "unknown answer"):
        next_state = json.loads(json.dumps(state))
        record = interview_engine.answer_unknown(
            next_state,
            unknown_id=unknown_id,
            answer_summary=answer_summary,
            evidence_refs=evidence_refs,
            satisfied_by=satisfied_by,
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="unknown answer",
            metadata={"unknown_id": unknown_id},
        )
    return {
        "project_dir": str(root),
        "unknown": record,
        "pending_unknown": interview_engine.pending_unknown(next_state),
        "gates": gate_engine.gate_status(next_state),
    }


def unknown_waive_command(
    project_dir: Path, *, unknown_id: str, reason: str
) -> dict[str, Any]:
    """Record that the user explicitly skipped one key unknown item."""

    root, state = _load_project(project_dir)
    with project_lock(root, "unknown waive"):
        next_state = json.loads(json.dumps(state))
        record = interview_engine.waive_unknown(
            next_state, unknown_id=unknown_id, reason=reason
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="unknown waive",
            metadata={"unknown_id": unknown_id},
        )
    return {
        "project_dir": str(root),
        "unknown": record,
        "pending_unknown": interview_engine.pending_unknown(next_state),
        "gates": gate_engine.gate_status(next_state),
    }


def plan_list_command(project_dir: Path) -> dict[str, Any]:
    """List the registered plans with their lifecycle state."""

    root, state = _load_project(project_dir)
    return {
        "project_dir": str(root),
        "plans": plan_engine.list_plans(state),
    }


def plan_submit_command(
    project_dir: Path, *, plan_type: str, plan_file: Path
) -> dict[str, Any]:
    """Submit a plan document: validate it and register it as a new version.

    The plan file is copied into the project as an immutable versioned file
    through the transaction engine.
    """

    root, state = _load_project(project_dir)
    source = Path(plan_file).resolve()
    with project_lock(root, "plan submit"):
        next_state = json.loads(json.dumps(state))
        prepared = plan_engine.submit_plan(
            next_state,
            project_dir=root,
            plan_type=plan_type,
            source_path=source,
        )
        record = prepared["record"]
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [
                transaction.FileOp(
                    target=prepared["relative_path"],
                    content=prepared["content"],
                )
            ],
            next_state,
            command="plan submit",
            metadata={"plan_id": record["id"], "plan_type": plan_type},
        )
    return {
        "project_dir": str(root),
        "plan": record,
        "path": prepared["relative_path"],
        "sha256": record["sha256"],
        "version": record["version"],
        "gate": plan_engine.PLAN_GATES.get(plan_type),
        "audit": prepared["audit"],
    }


def plan_confirm_command(
    project_dir: Path, *, plan_id: str, decision_id: str
) -> dict[str, Any]:
    """Bind a proposed plan to a confirmed decision of the governing gate."""

    root, state = _load_project(project_dir)
    with project_lock(root, "plan confirm"):
        next_state = json.loads(json.dumps(state))
        record = plan_engine.confirm_plan(
            next_state,
            plan_id=plan_id,
            decision_id=decision_id,
            project_dir=root,
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="plan confirm",
            metadata={"plan_id": plan_id, "decision_id": decision_id},
        )
    return {
        "project_dir": str(root),
        "plan": record,
        "gate": plan_engine.PLAN_GATES.get(record["type"]),
    }


def mode_preview_command(project_dir: Path, *, target_mode: str) -> dict[str, Any]:
    """Compute the impact of a mode switch without writing any file."""

    root, state = _load_project(project_dir)
    preview = mode_engine.mode_preview(state, target_mode=target_mode, project_dir=root)
    preview["project_dir"] = str(root)
    preview["writes_files"] = False
    return preview


def mode_switch_command(
    project_dir: Path, *, target_mode: str, decision_id: str
) -> dict[str, Any]:
    """Switch the project mode inside a transaction and propagate the effect."""

    root, state = _load_project(project_dir)
    with project_lock(root, "mode switch"):
        next_state = json.loads(json.dumps(state))
        result = mode_engine.switch_mode(
            next_state,
            target_mode=target_mode,
            decision_id=decision_id,
            project_dir=root,
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [],
            next_state,
            command="mode switch",
            metadata={"to_mode": target_mode, "decision_id": decision_id},
        )
    result["project_dir"] = str(root)
    result["mode"] = next_state["mode"]
    result["mode_history"] = list(next_state["mode_history"])
    return result


def init_project(
    project_dir: Path,
    *,
    title: str,
    mode: str = "full-survey",
    audience_profile: str = "academic",
    runtime_version: str | None = None,
) -> dict[str, Any]:
    """Create a v2 project and return the command result."""

    result = project_service.init_project(
        project_dir,
        title=title,
        mode=mode,
        audience_profile=audience_profile,
        runtime_version=runtime_version,
    )
    result["next_actions"] = [
        {
            "command": "mrp resume --dir " + result["project_dir"],
            "reason": "查看项目初始状态与下一步",
        }
    ]
    return result


def _recover_pending(root: Path) -> dict[str, Any]:
    """Finish or roll back interrupted transactions (design section 3.5 step 7).

    Runs only when journals are pending or a proven-stale lock is left. A live
    or unidentifiable lock holder is never pre-empted; a lock whose local pid
    is gone is reclaimed and reported. Every recovery action is appended to
    the event log so ``project.json`` keeps matching ``logs/events.jsonl``.
    """

    report: dict[str, Any] = {
        "performed": False,
        "actions": [],
        "reclaimed_lock": None,
        "event_seq": None,
    }
    pending = transaction.pending_transactions(root)
    holder = lock_holder_state(read_lock(root))
    if not pending and holder != "stale":
        return report
    reclaimed = reclaim_stale_lock(root)
    if not pending and reclaimed is None:
        return report
    with project_lock(root, "resume recover"):
        state = load_state(root)
        actions = transaction.recover(root)
        sequence = events.append_event(
            root,
            state,
            {
                "type": "recovery_performed",
                "reclaimed_lock": bool(reclaimed),
                "actions": [
                    {key: value for key, value in item.items() if key != "detail"}
                    for item in actions
                ],
            },
        )
        # 恢复只追加审计事件、不改业务状态：保持 updated_at 不变，已生成的
        # manifest（generated_at=updated_at）才能继续与状态重建结果一致。
        save_state(root, state)
        report["performed"] = True
        report["actions"] = actions
        report["reclaimed_lock"] = reclaimed
        report["event_seq"] = sequence
    return report


def resume_project(project_dir: Path) -> dict[str, Any]:
    """Return the unified recovery view of a project (design section 4.4).

    Interrupted transactions are recovered first; the returned view then shows
    the healed project and the ``recovery`` record of what was done.
    """

    root = Path(project_dir).resolve()
    load_state(root)
    recovery = _recover_pending(root)
    state = load_state(root)
    pending = transaction.pending_transactions(root)
    problems = integrity_report(root, state)
    stale_reviews = invalidation.stale_reviews_for_snapshot_change(state)
    view = resume_engine.build_resume_view(
        state,
        project_dir=root,
        pending_transactions=pending,
        integrity_problems=problems,
        stale_reviews=stale_reviews,
        lock=read_lock(root),
    )
    view["next_actions"] = resume_engine.next_actions_for(
        state,
        project_dir=root,
        pending_transactions=pending,
        integrity_problems=problems,
        invalidated=view["invalidated_artifacts"],
    )
    view["recovery"] = recovery
    return view


def validate_project(project_dir: Path) -> dict[str, Any]:
    """Run the read only full check on a project.

    The check raises a structured error when the project is not intact, so that
    the CLI layer maps it to the acceptance exit code without duplicating the
    rules.
    """

    result = project_service.validate_project(project_dir)
    if not result["ok"]:
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=result["project_dir"],
            reason="项目校验未通过："
            + "；".join(
                [
                    str(item.get("problem")) + " " + str(item.get("ref", ""))
                    for item in result["integrity_problems"]
                ]
                + ["stale 评审 " + item["id"] for item in result["stale_reviews"]]
                + result["release_blockers"]
            ),
            fix=[
                "按 mrp resume --dir <project> 列出的下一步重建失效产物",
                "不要手工修改状态文件",
            ],
            next_command="mrp resume --dir " + result["project_dir"],
            details=result,
        )
    return result
