"""Controlled mode switching (design section 4.5).

Design section 4.5 keeps the six entry modes but removes the permanent lock:

* preview computes the impact and writes nothing;
* switch requires a confirmed purpose or scope decision, updates the mode
  inside a transaction, appends the mode history and propagates the
  invalidation;
* no history file is ever deleted.

The mode decides which primary deliverables belong to the project and which
directories are needed. The directories are created lazily: a mode switch
lists the directories it still needs instead of creating an empty tree.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import invalidation
from mrp.engine.state import MODES, utc_now

__all__ = [
    "MODE_DELIVERABLES",
    "MODE_DIRECTORIES",
    "mode_preview",
    "switch_mode",
]


#: The primary deliverables of every mode, by the document kinds the v2
#: runtime registers.
MODE_DELIVERABLES: dict[str, tuple[str, ...]] = {
    "full-survey": (
        "research_design_docx",
        "questionnaire_docx",
        "sampling_fieldwork_docx",
        "report_docx",
    ),
    "design": (
        "research_design_docx",
        "questionnaire_docx",
        "sampling_fieldwork_docx",
    ),
    "analyze": ("report_docx",),
    "forecast": ("report_docx",),
    "review": ("report_docx",),
    "pipeline-test": ("report_docx",),
}


#: The directories every mode needs. They are created on demand, never as an
#: empty tree at init time.
MODE_DIRECTORIES: dict[str, tuple[str, ...]] = {
    "full-survey": (
        "inputs",
        "drafts",
        "plans",
        "artifacts",
        "deliverables",
        "deliverables/figures",
        "deliverables/tables",
        "reviews",
        "logs",
    ),
    "design": (
        "inputs",
        "drafts",
        "plans",
        "artifacts",
        "deliverables",
        "reviews",
        "logs",
    ),
    "analyze": (
        "inputs",
        "plans",
        "artifacts",
        "deliverables",
        "deliverables/figures",
        "deliverables/tables",
        "reviews",
        "logs",
    ),
    "forecast": (
        "inputs",
        "plans",
        "artifacts",
        "deliverables",
        "deliverables/figures",
        "deliverables/tables",
        "reviews",
        "logs",
    ),
    "review": (
        "inputs",
        "artifacts",
        "deliverables",
        "reviews",
        "logs",
    ),
    "pipeline-test": (
        "inputs",
        "plans",
        "artifacts",
        "deliverables",
        "logs",
    ),
}


def _validate_mode(mode: str) -> None:
    """Refuse an unknown mode with the list of the accepted ones."""

    if mode not in MODES:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--to",
            reason="未知的模式：" + str(mode),
            fix=["使用下列模式之一：" + "、".join(MODES)],
        )


def _current_deliverables(state: dict[str, Any]) -> list[str]:
    """Return the artifact kinds that currently belong to the delivery."""

    return [
        item["kind"]
        for item in state["artifacts"]
        if item["id"] in state["release"]["primary_deliverable_ids"]
    ]


def mode_preview(
    state: dict[str, Any], *, target_mode: str, project_dir: Path
) -> dict[str, Any]:
    """Compute the impact of a mode switch without writing any file.

    The preview reports the deliverable change, the release class effect, the
    artifacts and reviews that fall out of the delivery, and the directories
    the new mode still needs. Nothing is modified.
    """

    _validate_mode(target_mode)
    current_mode = state["mode"]
    before = set(MODE_DELIVERABLES.get(current_mode, ()))
    after = set(MODE_DELIVERABLES.get(target_mode, ()))
    required = list(MODE_DIRECTORIES.get(target_mode, ()))
    root = Path(project_dir).resolve()
    existing = [name for name in required if (root / name).is_dir()]
    missing = [name for name in required if name not in existing]
    release_class = state["release"]["release_class"]
    track_mode = state["tracks"]["mode"]
    release_class_effect = {
        "before": release_class,
        "after": release_class,
        "changes": False,
        "reason": (
            "发布类别跟随当前数据轨（"
            + str(track_mode)
            + "），模式切换不自动改变它"
        ),
    }
    if current_mode == target_mode:
        return {
            "from_mode": current_mode,
            "to_mode": target_mode,
            "changed": False,
            "deliverables": {
                "before": sorted(before),
                "after": sorted(after),
                "added": [],
                "removed": [],
            },
            "release_class": release_class_effect,
            "invalidated_artifacts": [],
            "stale_reviews": [],
            "artifacts_outside_delivery": [],
            "current_deliverable_kinds": _current_deliverables(state),
            "required_directories": required,
            "existing_directories": existing,
            "missing_directories": missing,
            "requires_decision": True,
            "writes_files": False,
        }
    outside = [
        item["id"]
        for item in state["artifacts"]
        if item["kind"] in before - after
    ]
    outside_set = set(outside)
    stale_reviews = [
        review["id"]
        for review in state["reviews"]
        if review["status"] in ("open", "completed")
        and any(item["ref"] in outside_set for item in review["subject"]["artifacts"])
    ]
    return {
        "from_mode": current_mode,
        "to_mode": target_mode,
        "changed": True,
        "deliverables": {
            "before": sorted(before),
            "after": sorted(after),
            "added": sorted(after - before),
            "removed": sorted(before - after),
        },
        "release_class": release_class_effect,
        "invalidated_artifacts": outside,
        "stale_reviews": stale_reviews,
        "artifacts_outside_delivery": outside,
        "current_deliverable_kinds": _current_deliverables(state),
        "required_directories": required,
        "existing_directories": existing,
        "missing_directories": missing,
        "requires_decision": True,
        "writes_files": False,
    }


def switch_mode(
    state: dict[str, Any],
    *,
    target_mode: str,
    decision_id: str,
    project_dir: Path,
) -> dict[str, Any]:
    """Switch the project mode inside a transaction and propagate the effect.

    The switch must be bound to a confirmed purpose or scope decision, so that
    the mode change is a recorded decision and not an unmotivated switch. The
    artifacts that no longer belong to the delivery are invalidated and the
    reviews bound to them become stale. No history file is deleted.
    """

    _validate_mode(target_mode)
    from mrp.engine import registry

    decision = registry.find_decision(state, decision_id)
    if decision is None:
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="模式切换引用的决策不存在：" + str(decision_id),
            fix=["先登记并确认 purpose 门的决策记录"],
        )
    if decision["gate"] != "purpose":
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="模式切换必须绑定 purpose 或 scope 决策，该决策属于 "
            + str(decision["gate"])
            + " 门",
            fix=["改用 purpose 门已确认的决策记录"],
            details={"actual_gate": decision["gate"]},
        )
    if decision["status"] != "active":
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="模式切换引用的决策状态为 " + decision["status"],
            fix=["改用一条 active 的 purpose 决策记录"],
        )
    if not decision.get("confirmation", {}).get("confirmed_at"):
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="模式切换引用的决策没有确认时间",
            fix=["先确认该决策记录"],
        )
    preview = mode_preview(state, target_mode=target_mode, project_dir=project_dir)
    previous_mode = state["mode"]
    state["mode"] = target_mode
    state["mode_history"].append(
        {
            "from": previous_mode,
            "to": target_mode,
            "decision_id": decision_id,
            "at": utc_now(),
        }
    )
    roots = list(preview["artifacts_outside_delivery"])
    propagation = invalidation.propagate(
        state,
        cause="项目模式切换为 " + target_mode + "，产物不再属于当前交付集合",
        cause_ref=decision_id,
        roots=roots,
    )
    removed_deliverables = [
        item
        for item in state["release"]["primary_deliverable_ids"]
        if item in set(roots)
    ]
    state["release"]["primary_deliverable_ids"] = [
        item
        for item in state["release"]["primary_deliverable_ids"]
        if item not in set(roots)
    ]
    return {
        "from_mode": previous_mode,
        "to_mode": target_mode,
        "decision_id": decision_id,
        "preview": preview,
        "invalidated": propagation["invalidated"],
        "stale_reviews": propagation["stale_reviews"],
        "release_status_before": propagation["release_status_before"],
        "release_status_after": propagation["release_status_after"],
        "removed_deliverable_ids": removed_deliverables,
        "mode_history_length": len(state["mode_history"]),
    }
