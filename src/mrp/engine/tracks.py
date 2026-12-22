"""Data track registration (design sections 5.1 and 5.2 item 7).

Design section 5.1 fixes the track model:

* `tracks.mode` is one of undecided, real, simulated_rehearsal or
  separate_tracks;
* `tracks.analysis` points at the single current analysis track and carries
  its dataset input, origin, provenance chain, simulation audit and row
  marker;
* `tracks.rehearsal` records the rehearsal track. When both tracks exist
  they are never merged.

The release class follows the data track, not the project mode: a real
analysis track means an evidence release, a simulated rehearsal track means a
rehearsal release. Step 4 deliberately left `release_class` untouched when
the project mode switches; this module does not change that rule, it only
derives the class from the track when the track itself changes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import provenance
from mrp.engine.state import TRACK_ROW_MARKER, utc_now

__all__ = [
    "TRACK_MODES",
    "TRACK_SLOTS",
    "derive_release_class",
    "derive_track_mode",
    "register_track",
    "track_status",
]


#: The four track modes of design section 5.1.
TRACK_MODES: tuple[str, ...] = (
    "undecided",
    "real",
    "simulated_rehearsal",
    "separate_tracks",
)

#: The two track slots of the state model.
TRACK_SLOTS: tuple[str, ...] = ("analysis", "rehearsal")


def _find_input(state: dict[str, Any], input_id: str) -> dict[str, Any] | None:
    """Return one registered input record by id."""

    for entry in state["inputs"]:
        if entry["id"] == input_id:
            return entry
    return None


def _conflict(
    code: ErrorCode,
    object_name: str,
    reason: str,
    fix: list[str],
    *,
    details: dict[str, Any] | None = None,
) -> MrpError:
    """Build the structured error of a track conflict."""

    return MrpError(
        code,
        object=object_name,
        reason=reason,
        fix=fix,
        details=details,
    )


def derive_track_mode(state: dict[str, Any]) -> str:
    """Derive the track mode from the two track slots.

    The mode is derived, never stored twice: two tracks with different origins
    mean separate tracks, a single track means the mode of its origin, and no
    track at all means undecided.
    """

    analysis = state["tracks"].get("analysis")
    rehearsal = state["tracks"].get("rehearsal")
    if analysis is None and rehearsal is None:
        return "undecided"
    origins = {
        str(slot.get("origin"))
        for slot in (analysis, rehearsal)
        if slot is not None and slot.get("origin")
    }
    if len(origins) > 1:
        return "separate_tracks"
    if not origins:
        return "undecided"
    origin = origins.pop()
    return provenance.TRACK_MODE_BY_ORIGIN.get(origin, "undecided")


def derive_release_class(state: dict[str, Any]) -> str | None:
    """Derive the release class from the current analysis track.

    A real analysis track means an evidence release; a simulated rehearsal
    track means a rehearsal release. The project mode does not enter the
    rule: Step 4 keeps the release class stable across a mode switch, and a
    mode switch never changes the data track.
    """

    analysis = state["tracks"].get("analysis")
    if not analysis:
        return None
    origin = str(analysis.get("origin") or "")
    return provenance.RELEASE_CLASS_BY_ORIGIN.get(origin)


def track_status(state: dict[str, Any]) -> dict[str, Any]:
    """Return the derived view of the two track slots."""

    tracks = state["tracks"]
    return {
        "mode": tracks.get("mode"),
        "derived_mode": derive_track_mode(state),
        "analysis": tracks.get("analysis"),
        "rehearsal": tracks.get("rehearsal"),
        "release_class": state["release"].get("release_class"),
        "derived_release_class": derive_release_class(state),
        "track_modes": list(TRACK_MODES),
    }


def register_track(
    state: dict[str, Any],
    project_dir: Path,
    *,
    slot: str,
    dataset_input_id: str,
    decision_id: str,
    verify: bool = True,
) -> dict[str, Any]:
    """Set one track slot to a registered dataset.

    The dataset is verified with the provenance gate before the slot is
    written: a simulated dataset without a simulation audit, a dataset whose
    hash no longer matches and a dataset of an unknown origin are all refused.
    The function is pure with respect to the file system; the caller commits
    the new state through the transaction engine.
    """

    from mrp.engine import registry

    if slot not in TRACK_SLOTS:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--track",
            reason="未知的轨道槽位：" + str(slot),
            fix=["使用 analysis 或 rehearsal"],
        )
    entry = _find_input(state, dataset_input_id)
    if entry is None:
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            dataset_input_id,
            "数据集未登记：" + dataset_input_id,
            [
                "用 mrp inspect 登记该数据集",
                "用 mrp track status 查看已登记的输入",
            ],
            details={"dataset_input_id": dataset_input_id},
        )
    decision = registry.find_decision(state, decision_id)
    if decision is None:
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="轨道设置引用的决策不存在：" + str(decision_id),
            fix=["先登记并确认 data 门的决策记录"],
        )
    if decision["gate"] != "data":
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="轨道设置必须引用 data 门决策，但 " + str(decision_id) + " 属于 "
            + str(decision["gate"]) + " 门",
            fix=["改用 data 门已确认的决策记录：mrp gate status --dir <project> --gate data"],
            details={"expected_gate": "data", "actual_gate": decision["gate"]},
        )
    if decision["status"] != "active":
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="轨道设置引用的决策状态为 " + str(decision["status"]),
            fix=["改用一条 active 的 data 决策记录"],
        )
    if not str((decision.get("confirmation") or {}).get("confirmed_at") or "").strip():
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="轨道设置引用的 data 决策没有确认记录：" + str(decision_id),
            fix=["先用 mrp gate confirm 登记并确认 data 门决策"],
        )

    verification: dict[str, Any] = {}
    if verify:
        report = provenance.verify_dataset(
            state,
            project_dir,
            dataset_input_id=dataset_input_id,
            release_class=None,
            require_current_track=False,
            object_name=entry["path"],
        )
        verification = report.to_dict()

    origin = str(entry["origin"])
    if origin == "unknown":
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            entry["path"],
            "来源未知的输入不能成为轨道数据集：" + entry["id"],
            [
                "用 mrp inspect 重新登记并声明真实或模拟来源",
                "来源未知的文件不得进入分析轨",
            ],
            details={"input_id": entry["id"]},
        )

    # Only the chain rebuilt from verified parent links and immutable quality
    # plans is authoritative; the stored chain field may be a legacy alias.
    chain = [str(item) for item in (verification.get("provenance_chain") or [])]
    if not chain and not verification:
        entry_provenance = entry.get("provenance") or {}
        chain = [str(item) for item in (entry_provenance.get("chain") or [])]
    record = {
        "dataset_input_id": entry["id"],
        "origin": origin,
        "provenance_chain": chain,
        "simulation_audit_id": entry.get("simulation_audit_id"),
        "row_marker": dict(TRACK_ROW_MARKER),
        "checked_at": utc_now(),
    }
    state["tracks"][slot] = record
    state["tracks"]["mode"] = derive_track_mode(state)

    release_class = derive_release_class(state)
    previous_release_class = state["release"].get("release_class")
    if release_class is not None:
        state["release"]["release_class"] = release_class

    return {
        "slot": slot,
        "track": record,
        "track_mode": state["tracks"]["mode"],
        "dataset": {
            "id": entry["id"],
            "path": entry["path"],
            "origin": origin,
            "sha256": entry["sha256"],
        },
        "decision_id": decision_id,
        "release_class_before": previous_release_class,
        "release_class_after": state["release"].get("release_class"),
        "verification": verification,
    }
