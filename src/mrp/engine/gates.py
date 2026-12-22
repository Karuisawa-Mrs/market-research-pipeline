"""Six-gate decision records and the machine enforcement matrix (design section 4).

Design section 4.1 replaces the v1 "six interview layers" with six decision
records. A gate is not a number of rounds: it is a recorded decision with a
rationale, evidence references, a user confirmation and a dependency on the
previous gate.

Design section 4.2 splits the work in two:

* the executor refuses what is decidable by rule: a missing record, an
  unconfirmed decision, an invalidated dependency, an evidence hash that no
  longer matches, an open blocking unknown item;
* the agent judges what the executor cannot: whether the research question is
  sharp, whether the sample is defensible, whether the limitation disclosure
  is honest.

The gate status is therefore derived from the records, never stored twice.
This module owns the derivation and the matrix that documents which rule
refuses what.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import canonical_sha256
from mrp.engine.registry import GATE_ORDER
from mrp.engine.state import utc_now

__all__ = [
    "GATE_DEPENDENCIES",
    "GATE_ORDER",
    "MACHINE_ENFORCEMENT",
    "blockers_for_gate",
    "decision_digest",
    "gate_status",
    "normalize_question",
    "open_blocking_unknowns",
    "record_decision",
    "require_gate_confirmed",
    "validate_evidence_refs",
]


#: The dependency edge of every gate: a gate depends on the previous one.
GATE_DEPENDENCIES: dict[str, str | None] = {
    "purpose": None,
    "design": "purpose",
    "data": "design",
    "method": "data",
    "inference": "method",
    "release": "inference",
}

#: The machine enforcement matrix of design section 4.2.
#:
#: Each entry names the rule the executor enforces and the judgement the agent
#: keeps. The matrix is data, not prose: the CLI reports it so that a reader
#: can see exactly which gate rejects which concrete defect.
MACHINE_ENFORCEMENT: dict[str, dict[str, Any]] = {
    "purpose": {
        "enforced": [
            "决策记录非空且含理由",
            "依赖门无失效",
            "确认时间存在",
            "该门无 open 的阻塞未知项",
        ],
        "judged_by_agent": [
            "研究问题是否清晰",
            "范围与资源是否匹配",
            "停止条件是否合理",
        ],
        "rejects": [
            "记录缺失",
            "依赖失效",
            "哈希失效",
            "开放阻塞未知项",
        ],
    },
    "design": {
        "enforced": [
            "问卷或抽样计划已 confirmed",
            "计划通过语义校验",
            "证据哈希一致",
        ],
        "judged_by_agent": [
            "题目措辞",
            "内容效度",
            "路由逻辑合理性",
            "抽样可辩护性",
        ],
        "rejects": ["记录缺失", "计划未确认", "证据不一致", "哈希失效"],
    },
    "data": {
        "enforced": [
            "分析轨数据已登记且等于当前分析轨",
            "行标记、来源与模拟审计哈希交叉核验通过",
            "模拟计划含覆盖比例与关键分布比例且已确认",
            "质量计划输出路径受保护且 provenance 链保留",
        ],
        "judged_by_agent": [
            "清洗是否合理",
            "缺失机制解释",
            "异常值处理是否符合研究情境",
        ],
        "rejects": ["记录缺失", "轨冲突", "审计不一致", "路径越界"],
    },
    "method": {
        "enforced": [
            "计划已 confirmed 且绑定 method 决策哈希",
            "naive 基线存在",
            "预测区间覆盖 80% 与 95%",
            "显式 order 与 seasonal_order",
            "字段审计无静默忽略",
        ],
        "judged_by_agent": [
            "方法是否最小充分",
            "前提是否成立",
            "多重比较处理是否恰当",
        ],
        "rejects": ["计划未确认", "基线缺失", "字段未登记", "哈希失效"],
    },
    "inference": {
        "enforced": [
            "推断边界文本非空",
            "结果引用存在且当前有效",
        ],
        "judged_by_agent": [
            "论证是否过度",
            "因果表述是否克制",
            "限制是否诚实完整",
        ],
        "rejects": ["记录缺失", "边界为空", "引用失效"],
    },
    "release": {
        "enforced": [
            "核心 DOCX 通过结构与布局验收",
            "评审主体绑定当前哈希且无阻塞项",
            "accepted_limitation 三要素齐备",
            "manifest 一致",
            "无 stale 依赖",
            "发布决策 confirmed",
        ],
        "judged_by_agent": [
            "品质是否达到发布标准",
            "评审是否实质",
            "是否建议发布",
        ],
        "rejects": ["记录缺失", "评审 stale", "限制未披露", "manifest 不一致"],
    },
}


def normalize_question(text: str) -> str:
    """Return the comparable form of one question text.

    Two questions are duplicates when their comparable forms match inside the
    same gate. The comparison ignores case, whitespace and punctuation so that
    a reworded question is still recognised as the same question.
    """

    characters = []
    for character in str(text).strip().lower():
        if character.isalnum() or "\u4e00" <= character <= "\u9fff":
            characters.append(character)
        elif character.isspace():
            characters.append(" ")
    return " ".join("".join(characters).split())


def decision_digest(record: dict[str, Any]) -> str:
    """Return the digest that a plan or a mode switch binds to.

    The digest covers the decision text, the rationale, the evidence hashes
    and the confirmation timestamp. Changing any of them changes the digest,
    which is what makes a modified decision detectable.
    """

    evidence = sorted(
        (
            str(item.get("kind", "")),
            str(item.get("ref", "")),
            str(item.get("sha256") or ""),
        )
        for item in record.get("evidence_refs", [])
    )
    return canonical_sha256(
        {
            "id": str(record.get("id", "")),
            "gate": str(record.get("gate", "")),
            "decision": str(record.get("decision", "")),
            "rationale": str(record.get("rationale", "")),
            "evidence": evidence,
            "confirmed_at": str(record.get("confirmation", {}).get("confirmed_at", "")),
        }
    )

def active_decisions(state: dict[str, Any], gate: str) -> list[dict[str, Any]]:
    """Return the active decision records of one gate."""

    return [
        item
        for item in state["decisions"]
        if item["gate"] == gate and item["status"] == "active"
    ]


def open_blocking_unknowns(state: dict[str, Any], gate: str) -> list[dict[str, Any]]:
    """Return the open blocking unknown items of one gate."""

    return [
        item
        for item in state["interview"]["unknowns"]
        if item["gate"] == gate
        and item["status"] == "open"
        and item["blocking"]
    ]


def _current_hash(state: dict[str, Any], kind: str | None, ref: str | None) -> str | None:
    """Return the current hash of a registered object, or None when unknown."""

    if not ref:
        return None
    collections = {
        "artifact": state["artifacts"],
        "input": state["inputs"],
        "plan": state["plans"],
    }
    for entry in collections.get(str(kind or ""), []):
        if entry["id"] == ref:
            return str(entry["sha256"])
    for entries in collections.values():
        for entry in entries:
            if entry["id"] == ref:
                return str(entry["sha256"])
    return None


def _evidence_problems(
    state: dict[str, Any],
    record: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return the evidence references whose hash no longer matches."""

    problems: list[dict[str, Any]] = []
    for reference in record.get("evidence_refs", []):
        expected = reference.get("sha256")
        if not expected:
            continue
        actual = _current_hash(state, reference.get("kind"), reference.get("ref"))
        if actual is None:
            problems.append(
                {
                    "kind": reference.get("kind"),
                    "ref": reference.get("ref"),
                    "problem": "missing",
                    "expected_sha256": expected,
                }
            )
        elif actual != expected:
            problems.append(
                {
                    "kind": reference.get("kind"),
                    "ref": reference.get("ref"),
                    "problem": "tampered",
                    "expected_sha256": expected,
                    "actual_sha256": actual,
                }
            )
    return problems


def validate_evidence_refs(state: dict[str, Any], record: dict[str, Any]) -> None:
    """Reject a decision whose evidence hash no longer matches the registry."""

    problems = _evidence_problems(state, record)
    if not problems:
        return
    detail = "；".join(str(item["ref"]) + " " + str(item["problem"]) for item in problems)
    raise MrpError(
        ErrorCode.HASH_MISMATCH,
        object=record["id"],
        reason="决策记录的证据哈希与当前登记不一致：" + detail,
        fix=[
            "重新核对证据文件并更新证据引用中的哈希",
            "或重新登记一条引用最新证据的决策记录",
        ],
        details={"evidence_problems": problems},
    )


def blockers_for_gate(state: dict[str, Any], gate: str) -> list[dict[str, Any]]:
    """Return every reason the gate is not valid, in reporting order.

    An empty list means the gate is valid. The reasons are derived from the
    records, never stored in a second source of truth.
    """

    blockers: list[dict[str, Any]] = []
    for unknown in open_blocking_unknowns(state, gate):
        blockers.append(
            {
                "code": ErrorCode.UNKNOWN_OPEN_BLOCKS_GATE.value,
                "reason": "该门仍有 open 的阻塞未知项：" + unknown["question"],
                "gate": gate,
                "unknown_id": unknown["id"],
            }
        )
    records = active_decisions(state, gate)
    if not records:
        blockers.append(
            {
                "code": ErrorCode.GATE_NOT_CONFIRMED.value,
                "reason": "该门还没有已确认的决策记录",
                "gate": gate,
            }
        )
        return blockers
    record = records[-1]
    if not record.get("decision", "").strip() or not record.get("rationale", "").strip():
        blockers.append(
            {
                "code": ErrorCode.GATE_NOT_CONFIRMED.value,
                "reason": "决策记录的决定或理由为空",
                "gate": gate,
                "decision_id": record["id"],
            }
        )
    if not record.get("confirmation", {}).get("confirmed_at"):
        blockers.append(
            {
                "code": ErrorCode.GATE_NOT_CONFIRMED.value,
                "reason": "决策记录没有确认时间",
                "gate": gate,
                "decision_id": record["id"],
            }
        )
    dependency = GATE_DEPENDENCIES.get(gate)
    if dependency is not None:
        dependency_blockers = blockers_for_gate(state, dependency)
        if dependency_blockers:
            blockers.append(
                {
                    "code": ErrorCode.GATE_NOT_CONFIRMED.value,
                    "reason": "依赖门 " + dependency + " 尚未有效",
                    "gate": gate,
                    "depends_on": dependency,
                    "dependency_blockers": dependency_blockers,
                }
            )
    for problem in _evidence_problems(state, record):
        blockers.append(
            {
                "code": ErrorCode.HASH_MISMATCH.value,
                "reason": "证据 " + str(problem["ref"]) + " 的哈希已失效",
                "gate": gate,
                "decision_id": record["id"],
                "evidence_problem": problem,
            }
        )
    return blockers

def gate_status(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the validity overview of every gate.

    The result keeps the shape the Step 3 registry produced (confirmed,
    decision_ids, confirmed_at) and adds the derived blockers, so that a
    reader can see not only whether a gate is valid but what is missing.
    """

    status: dict[str, dict[str, Any]] = {}
    for gate in GATE_ORDER:
        records = active_decisions(state, gate)
        blockers = blockers_for_gate(state, gate)
        status[gate] = {
            "confirmed": bool(records) and not blockers,
            "decision_ids": [item["id"] for item in records],
            "confirmed_at": (
                records[-1]["confirmation"]["confirmed_at"] if records else None
            ),
            "depends_on": GATE_DEPENDENCIES.get(gate),
            "valid": not blockers,
            "blockers": blockers,
        }
    return status


def require_gate_confirmed(state: dict[str, Any], gate: str) -> dict[str, Any]:
    """Return the active decision of a valid gate, or refuse with a clear error.

    This is the machine enforcement the CLI calls before it executes anything
    that the gate governs.
    """

    if gate not in GATE_ORDER:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--gate",
            reason="未知的门：" + str(gate),
            fix=["使用下列门之一：" + "、".join(GATE_ORDER)],
        )
    blockers = blockers_for_gate(state, gate)
    if blockers:
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=gate,
            reason="门 " + gate + " 未确认：" + str(blockers[0]["reason"]),
            fix=[
                "先登记并确认该门的决策记录：mrp gate confirm --dir <project> --gate "
                + gate
                + " --decision-file <json>",
                "解决该门仍处于 open 的阻塞未知项",
            ],
            details={"gate": gate, "blockers": blockers},
        )
    records = active_decisions(state, gate)
    return records[-1]
def record_decision(
    state: dict[str, Any],
    *,
    gate: str,
    topic: str,
    decision: str,
    rationale: str,
    evidence_refs: Iterable[dict[str, Any]] = (),
    depends_on: Iterable[str] = (),
    confirmed_at: str | None = None,
    channel: str = "cli",
    supersedes: str | None = None,
) -> dict[str, Any]:
    """Append one confirmed decision record for a gate.

    The dependency edges are written from the gate model rather than from the
    caller, so a decision can never claim a dependency that the gate order
    does not have.
    """

    from mrp.engine import registry

    if gate not in GATE_ORDER:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--gate",
            reason="未知的门：" + str(gate),
            fix=["使用下列门之一：" + "、".join(GATE_ORDER)],
        )
    if not str(decision).strip() or not str(rationale).strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--decision-file",
            reason="决策内容与理由都不能为空",
            fix=["在决策文件中同时填写 decision 与 rationale"],
        )
    expected_dependency = GATE_DEPENDENCIES.get(gate)
    declared = list(depends_on)
    if expected_dependency is None and declared:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="depends_on",
            reason="门 " + gate + " 没有上游依赖，不能声明 depends_on",
            fix=["删除 depends_on，或把决策登记到有上游依赖的门上"],
        )
    if expected_dependency is not None:
        if declared:
            known = {item["id"] for item in state["decisions"]}
            unknown = [item for item in declared if item not in known]
            if unknown:
                raise MrpError(
                    ErrorCode.INVALID_ARGUMENT,
                    object="depends_on",
                    reason="depends_on 引用了不存在的决策记录：" + "、".join(unknown),
                    fix=["只引用已经登记的决策 id"],
                )
        else:
            declared = [item["id"] for item in active_decisions(state, expected_dependency)]
    return registry.register_decision(
        state,
        gate=gate,
        topic=topic or gate,
        decision=decision,
        rationale=rationale,
        evidence_refs=evidence_refs,
        depends_on=declared,
        confirmed_at=confirmed_at or utc_now(),
        channel=channel,
        supersedes=supersedes,
    )
