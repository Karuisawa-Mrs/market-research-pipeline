"""Key unknown item driven interview (design section 4.3).

Design section 4.3 replaces the v1 round counter with the only criterion that
means something: a gate advances when it has no open blocking unknown item
left. The interview is therefore driven by the unknowns that matter for the
next decision, not by a number of turns.

The rules the executor enforces:

* only one pending unknown at a time, so the conversation stays focused;
* an answer must carry a non-empty answer summary, which removes the v1 empty
  turn counting (S2-01);
* a question that is already registered inside the same gate is refused, so a
  resolved question is not asked again;
* a question that existing material already answers is closed through
  satisfied_by instead of being asked;
* the round limit is a runaway guard only: reaching it blocks new questions
  but never counts as completion.

The v1 mechanical advance fields (minimum rounds per layer, convergence
signals, the forced health check every five turns) are deliberately not
implemented here. They counted turns instead of progress. The interaction
discipline that survives (mirror first, one or two focused questions, do not
ask what the material already answers) belongs to the agent protocol written
in the references, not to a code judgement.
"""

from __future__ import annotations

from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.ids import next_id
from mrp.engine.gates import GATE_ORDER, normalize_question
from mrp.engine.state import utc_now

__all__ = [
    "answer_unknown",
    "limit_reached_reason",
    "list_unknowns",
    "open_unknown",
    "pending_unknown",
    "waive_unknown",
    "unknown_counts",
    "unknown_limits",
    "unknown_record",
]


def unknown_limits(state: dict[str, Any]) -> dict[str, int]:
    """Return the runaway protection limits of the interview."""

    limits = state["interview"]["limits"]
    return {"total": int(limits["total"]), "per_gate": int(limits["per_gate"])}


def unknown_counts(state: dict[str, Any]) -> dict[str, Any]:
    """Return how many questions were asked, overall and per gate."""

    return dict(state["interview"]["counts"])


def pending_unknown(state: dict[str, Any]) -> dict[str, Any] | None:
    """Return the one open question that is waiting for an answer."""

    pending_id = state["interview"]["pending_unknown_id"]
    if pending_id is None:
        return None
    for item in state["interview"]["unknowns"]:
        if item["id"] == pending_id:
            return item
    return None


def unknown_record(state: dict[str, Any], unknown_id: str) -> dict[str, Any]:
    """Return one unknown item record, or refuse with a clear error."""

    for item in state["interview"]["unknowns"]:
        if item["id"] == unknown_id:
            return item
    raise MrpError(
        ErrorCode.FILE_NOT_FOUND,
        object=unknown_id,
        reason="未知项不存在：" + unknown_id,
        fix=["运行 mrp unknown list --dir <project> 查看已登记的未知项"],
    )


def _duplicate_unknown(
    state: dict[str, Any], gate: str, question: str
) -> dict[str, Any] | None:
    """Return the unknown item that already asks this question in this gate."""

    target = normalize_question(question)
    if not target:
        return None
    for item in state["interview"]["unknowns"]:
        if item["gate"] != gate:
            continue
        if normalize_question(item["question"]) == target:
            return item
    return None


def limit_reached_reason(state: dict[str, Any], gate: str) -> str | None:
    """Return the reason the interview is blocked, or None when it is not."""

    if state["interview"]["limit_hit"]:
        return "访谈已达轮次上限，需要用户显式决定扩限或收束"
    limits = unknown_limits(state)
    counts = state["interview"]["counts"]
    if counts["total_asked"] >= limits["total"]:
        return (
            "访谈总提问数已达上限 " + str(limits["total"]) + "，需要用户显式决定扩限或收束"
        )
    if counts["per_gate"].get(gate, 0) >= limits["per_gate"]:
        return (
            "门 " + gate + " 的提问数已达上限 " + str(limits["per_gate"])
            + "，需要用户显式决定扩限或收束"
        )
    return None


def open_unknown(
    state: dict[str, Any],
    *,
    gate: str,
    question: str,
    why_it_matters: str,
    blocking: bool = True,
) -> dict[str, Any]:
    """Register one open key unknown item and make it the pending question.

    A question that is already registered inside the same gate is refused: the
    interview must not ask twice what it already asked.
    """

    if gate not in GATE_ORDER:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--gate",
            reason="未知的门：" + str(gate),
            fix=["使用下列门之一：" + "、".join(GATE_ORDER)],
        )
    if not str(question).strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--question",
            reason="问题文本不能为空",
            fix=["写下一个会改变下一步决定的关键未知项"],
        )
    if not str(why_it_matters).strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--why",
            reason="必须说明该未知项会改变哪个决定或门",
            fix=["在 --why 中写明它会改变哪个决定或哪道门"],
        )
    pending = pending_unknown(state)
    if pending is not None:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=pending["id"],
            reason="已有待答关键未知项：" + pending["question"],
            fix=[
                "先回答或跳过待答未知项：mrp unknown answer --dir <project> --id "
                + pending["id"]
                + " --answer-summary <摘要>",
            ],
            details={"pending_unknown_id": pending["id"]},
        )
    duplicate = _duplicate_unknown(state, gate, question)
    if duplicate is not None:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=duplicate["id"],
            reason="同一门内重复提问，已登记过相同问题：" + duplicate["question"],
            fix=[
                "不要重复提问；该未知项状态为 " + duplicate["status"],
                "如需改变结论，请登记新的决策记录而不是重复提问",
            ],
            details={"duplicate_unknown_id": duplicate["id"]},
        )
    blocked = limit_reached_reason(state, gate)
    if blocked is not None:
        state["interview"]["limit_hit"] = True
        raise MrpError(
            ErrorCode.INTERVIEW_LIMIT_REACHED,
            object=gate,
            reason=blocked,
            fix=[
                "上限只是失控保护，不代表访谈已完成",
                "请用户显式决定：扩限后继续提问，或收束当前门并记录取舍",
            ],
            details={
                "gate": gate,
                "limits": unknown_limits(state),
                "counts": unknown_counts(state),
            },
        )
    unknown_id = next_id(
        "unknown", [item["id"] for item in state["interview"]["unknowns"]]
    )
    record = {
        "id": unknown_id,
        "gate": gate,
        "question": question,
        "why_it_matters": why_it_matters,
        "blocking": bool(blocking),
        "status": "open",
        "answer_summary": None,
        "evidence_refs": [],
        "satisfied_by": None,
        "asked_at": utc_now(),
        "resolved_at": None,
    }
    state["interview"]["unknowns"].append(record)
    state["interview"]["pending_unknown_id"] = unknown_id
    state["interview"]["counts"]["total_asked"] += 1
    state["interview"]["counts"]["per_gate"][gate] = (
        state["interview"]["counts"]["per_gate"].get(gate, 0) + 1
    )
    return record


def _clear_pending(state: dict[str, Any], unknown_id: str) -> None:
    """Release the pending slot when the pending item leaves the open state."""

    if state["interview"]["pending_unknown_id"] == unknown_id:
        state["interview"]["pending_unknown_id"] = None


def answer_unknown(
    state: dict[str, Any],
    *,
    unknown_id: str,
    answer_summary: str,
    evidence_refs: list[dict[str, Any]] | None = None,
    satisfied_by: str | None = None,
) -> dict[str, Any]:
    """Close one unknown item with an answer or with existing material.

    An empty answer summary is refused: the v1 empty turn counter is exactly
    what this rule removes (S2-01). An answer that points at material that
    already answers the question closes the item through satisfied_by, so the
    question is not asked again.
    """

    record = unknown_record(state, unknown_id)
    if record["status"] != "open":
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=unknown_id,
            reason="未知项状态为 " + record["status"] + "，不能重复回答",
            fix=["该未知项已经关闭；如需改变结论请登记新的未知项"],
        )
    summary = str(answer_summary or "").strip()
    if not summary:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--answer-summary",
            reason="回答摘要不能为空",
            fix=[
                "写下用户的实际回答要点；空回答不会被记录，也不会推进任何门",
            ],
        )
    if satisfied_by is not None and not str(satisfied_by).strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--satisfied-by",
            reason="satisfied_by 不能是空字符串",
            fix=["填写指向已有材料的路径或标识，或去掉该参数"],
        )
    record["status"] = "resolved"
    record["answer_summary"] = summary
    record["evidence_refs"] = list(evidence_refs or [])
    record["satisfied_by"] = satisfied_by
    record["resolved_at"] = utc_now()
    _clear_pending(state, unknown_id)
    return record


def waive_unknown(
    state: dict[str, Any],
    *,
    unknown_id: str,
    reason: str,
    confirmed_by_user: bool = True,
) -> dict[str, Any]:
    """Record that the user explicitly skipped one unknown item.

    A skip is not a resolution: the item keeps its text so that the gate
    report shows what was left unanswered and why.
    """

    record = unknown_record(state, unknown_id)
    if record["status"] != "open":
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=unknown_id,
            reason="未知项状态为 " + record["status"] + "，不能重复跳过",
            fix=["该未知项已经关闭"],
        )
    if not str(reason or "").strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--reason",
            reason="跳过理由不能为空",
            fix=["写明用户为什么可以跳过这个未知项"],
        )
    if not confirmed_by_user:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--confirmed-by-user",
            reason="跳过必须由用户显式确认",
            fix=["确认用户确实同意跳过后再记录"],
        )
    record["status"] = "waived"
    record["answer_summary"] = str(reason).strip()
    record["resolved_at"] = utc_now()
    _clear_pending(state, unknown_id)
    return record


def list_unknowns(
    state: dict[str, Any], *, gate: str | None = None
) -> list[dict[str, Any]]:
    """Return the unknown items, optionally filtered by gate or status."""

    items = state["interview"]["unknowns"]
    if gate is not None:
        items = [item for item in items if item["gate"] == gate]
    return [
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
            "asked_at": item["asked_at"],
            "resolved_at": item["resolved_at"],
        }
        for item in items
    ]
