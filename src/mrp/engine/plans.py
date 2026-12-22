"""Plan lifecycle: submit, confirm and stale detection (design section 8.2).

Design section 8.2 gives the plan three states:

* submit validates the document against the plan Schema and the algorithm
  layer field audit, stores it as an immutable versioned file and registers
  it as proposed;
* confirm binds the plan to a confirmed decision of the gate that governs it,
  so that only a bound plan may be executed;
* stale detection compares the registered hash with the file on disk and the
  bound decision digest with the decision record, so that a modified plan or
  a modified decision is refused instead of silently executed.

The plan file is immutable: a change means a new version with a new file and a
new identifier. The previous version stays in the state as history.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.algorithms.plans import (
    audit_plan_fields,
    validate_analysis_plan,
    validate_forecast_plan,
)
from mrp.algorithms.questionnaire import validate_questionnaire_spec
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_bytes, sha256_file
from mrp.engine import gates as gate_engine
from mrp.engine import registry
from mrp.engine.state import utc_now

__all__ = [
    "PLAN_TYPES",
    "PLAN_GATES",
    "confirm_plan",
    "list_plans",
    "plan_stale_reasons",
    "require_confirmed_plan",
    "submit_plan",
    "validate_plan_document",
]


#: The plan types the v2 runtime accepts.
PLAN_TYPES: tuple[str, ...] = (
    "questionnaire",
    "sampling",
    "simulation",
    "quality",
    "analysis",
    "forecast",
)

#: The gate that governs each plan type. A plan can only be confirmed with a
#: confirmed decision of that gate.
PLAN_GATES: dict[str, str] = {
    "questionnaire": "design",
    "sampling": "design",
    "simulation": "data",
    "quality": "data",
    "analysis": "method",
    "forecast": "method",
}


def _load_json_document(path: Path) -> dict[str, Any]:
    """Read one plan document and convert every failure into a structured error."""

    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(path),
            reason="计划文件不存在：" + str(path),
            fix=["确认 --file 路径，或先创建该计划文件"],
        ) from exc
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(path),
            reason="计划文件不是有效的 UTF-8 文本：" + str(exc),
            fix=["用 UTF-8 编码另存计划 JSON 后重新提交", "不要提交二进制或其他编码的文件"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(path),
            reason="无法读取计划文件：" + str(exc),
            fix=["检查文件权限后重试"],
        ) from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(path),
            reason="计划文件不是合法 JSON：" + str(exc),
            fix=["修正 JSON 语法后重新提交"],
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    if not isinstance(document, dict):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=str(path),
            reason="计划文件必须是 JSON 对象",
            fix=["把计划写成一个 JSON 对象"],
        )
    return document


def validate_plan_document(plan_type: str, document: dict[str, Any]) -> dict[str, Any]:
    """Validate one plan document against the Schema and the algorithm layer.

    The Schema check is structural; the field audit is semantic. Both run on
    submit, so a plan that reaches the registry is already valid.
    """

    if plan_type not in PLAN_TYPES:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--type",
            reason="未知的计划类型：" + str(plan_type),
            fix=["使用下列类型之一：" + "、".join(PLAN_TYPES)],
        )
    from mrp.engine.schemas import PLAN_SCHEMAS, validate_document

    validate_document(document, PLAN_SCHEMAS[plan_type])
    if plan_type == "analysis":
        audit = validate_analysis_plan(document)
    elif plan_type == "forecast":
        audit = validate_forecast_plan(document)
    else:
        audit = audit_plan_fields(plan_type, document)
        if plan_type == "questionnaire":
            validate_questionnaire_spec(document)
    return audit


def _next_version(state: dict[str, Any], plan_type: str) -> int:
    """Return the next plan version for one plan type."""

    versions = [
        int(item["version"])
        for item in state["plans"]
        if item["type"] == plan_type
    ]
    return max(versions) + 1 if versions else 1


def submit_plan(
    state: dict[str, Any],
    *,
    project_dir: Path,
    plan_type: str,
    source_path: Path,
    document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a plan document and register it as a new proposed version.

    The plan file is copied into the project as an immutable versioned file.
    The caller writes that file through the transaction engine, so this
    function only computes the target name and the registry record.
    """

    if plan_type not in PLAN_TYPES:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--type",
            reason="未知的计划类型：" + str(plan_type),
            fix=["使用下列类型之一：" + "、".join(PLAN_TYPES)],
        )
    source = Path(source_path).resolve()
    payload = document if document is not None else _load_json_document(source)
    audit = validate_plan_document(plan_type, payload)
    version = _next_version(state, plan_type)
    plan_id = registry.next_id("plan", [item["id"] for item in state["plans"]])
    relative_path = "plans/" + registry.plan_file_name(plan_id, plan_type, version)
    content = (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + chr(10)
    ).encode("utf-8")
    record = {
        "id": plan_id,
        "type": plan_type,
        "version": version,
        "path": relative_path,
        "sha256": sha256_bytes(content),
        "status": "proposed",
        "decision_id": None,
        "decision_digest": None,
        "submitted_at": utc_now(),
        "confirmed_at": None,
        "supersedes": None,
    }
    state["plans"].append(record)
    return {
        "record": record,
        "content": content,
        "relative_path": relative_path,
        "source_path": str(source),
        "audit": audit,
    }


def plan_stale_reasons(
    state: dict[str, Any], plan: dict[str, Any], project_dir: Path
) -> list[dict[str, Any]]:
    """Return every reason the plan may not be executed as it stands."""

    reasons: list[dict[str, Any]] = []
    root = Path(project_dir).resolve()
    path = root / plan["path"]
    if not path.is_file():
        reasons.append(
            {
                "code": ErrorCode.PLAN_STALE.value,
                "reason": "计划文件缺失：" + plan["path"],
                "ref": plan["id"],
            }
        )
        return reasons
    actual = sha256_file(path)
    if actual != plan["sha256"]:
        reasons.append(
            {
                "code": ErrorCode.PLAN_STALE.value,
                "reason": "计划文件在登记后被修改",
                "ref": plan["id"],
                "expected_sha256": plan["sha256"],
                "actual_sha256": actual,
            }
        )
    decision_id = plan.get("decision_id")
    if decision_id:
        decision = registry.find_decision(state, decision_id)
        if decision is None:
            reasons.append(
                {
                    "code": ErrorCode.PLAN_STALE.value,
                    "reason": "计划绑定的决策记录不存在：" + str(decision_id),
                    "ref": plan["id"],
                }
            )
        else:
            expected_gate = PLAN_GATES.get(plan["type"])
            if expected_gate and decision["gate"] != expected_gate:
                reasons.append(
                    {
                        "code": ErrorCode.PLAN_STALE.value,
                        "reason": "计划绑定了不属于 "
                        + str(expected_gate)
                        + " 门的决策记录",
                        "ref": plan["id"],
                    }
                )
            if decision["status"] != "active":
                reasons.append(
                    {
                        "code": ErrorCode.PLAN_STALE.value,
                        "reason": "计划绑定的决策记录状态为 " + decision["status"],
                        "ref": plan["id"],
                    }
                )
            else:
                expected_digest = plan.get("decision_digest")
                actual_digest = gate_engine.decision_digest(decision)
                if expected_digest and expected_digest != actual_digest:
                    reasons.append(
                        {
                            "code": ErrorCode.PLAN_STALE.value,
                            "reason": "计划绑定的决策记录在确认后被修改",
                            "ref": plan["id"],
                            "expected_sha256": expected_digest,
                            "actual_sha256": actual_digest,
                        }
                    )
    return reasons


def confirm_plan(
    state: dict[str, Any],
    *,
    plan_id: str,
    decision_id: str,
    project_dir: Path,
) -> dict[str, Any]:
    """Bind a proposed plan to a confirmed decision of the governing gate.

    The decision must belong to the gate that governs the plan type and that
    gate must be valid. A plan that is already confirmed, superseded or
    modified on disk is refused.
    """

    plan = registry.find_plan(state, plan_id)
    if plan is None:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=plan_id,
            reason="计划不存在：" + plan_id,
            fix=["运行 mrp plan list --dir <project> 查看已登记的计划"],
        )
    if plan["status"] == "confirmed":
        raise MrpError(
            ErrorCode.PLAN_STALE,
            object=plan_id,
            reason="计划已经确认，不能重复确认",
            fix=["提交新版本计划并重新确认"],
        )
    if plan["status"] != "proposed":
        raise MrpError(
            ErrorCode.PLAN_STALE,
            object=plan_id,
            reason="计划状态为 " + plan["status"] + "，不能确认",
            fix=["提交新版本计划并重新确认"],
        )
    stale = plan_stale_reasons(state, plan, project_dir)
    if stale:
        raise MrpError(
            ErrorCode.PLAN_STALE,
            object=plan_id,
            reason="计划已失效：" + str(stale[0]["reason"]),
            fix=["提交新版本计划并重新确认"],
            details={"plan_id": plan_id, "reasons": stale},
        )
    expected_gate = PLAN_GATES.get(plan["type"])
    decision = registry.find_decision(state, decision_id)
    if decision is None:
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="确认计划引用的决策不存在：" + str(decision_id),
            fix=["先登记并确认 " + str(expected_gate) + " 门的决策记录"],
            details={"expected_gate": expected_gate},
        )
    if expected_gate and decision["gate"] != expected_gate:
        raise MrpError(
            ErrorCode.GATE_NOT_CONFIRMED,
            object=decision_id,
            reason="该计划由 "
            + str(expected_gate)
            + " 门管辖，但引用的决策属于 "
            + str(decision["gate"])
            + " 门",
            fix=["改用 " + str(expected_gate) + " 门已确认的决策记录"],
            details={"expected_gate": expected_gate, "actual_gate": decision["gate"]},
        )
    gate_engine.require_gate_confirmed(state, str(expected_gate))
    plan["status"] = "confirmed"
    plan["decision_id"] = decision_id
    plan["confirmed_at"] = utc_now()
    plan["decision_digest"] = gate_engine.decision_digest(decision)
    return plan


def require_confirmed_plan(
    state: dict[str, Any], plan_id: str, project_dir: Path
) -> dict[str, Any]:
    """Return a confirmed and unmodified plan, or refuse with a clear error.

    This is the gate that every executing command calls before it runs.
    """

    plan = registry.find_plan(state, plan_id)
    if plan is None:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=plan_id,
            reason="计划不存在：" + plan_id,
            fix=["运行 mrp plan list --dir <project> 查看已登记的计划"],
        )
    if plan["status"] != "confirmed":
        raise MrpError(
            ErrorCode.PLAN_NOT_CONFIRMED,
            object=plan_id,
            reason="计划未确认（当前状态 " + plan["status"] + "）",
            fix=[
                "先确认该计划：mrp plan confirm --dir <project> --plan "
                + plan_id
                + " --decision <D-id>",
            ],
            details={"plan_id": plan_id, "status": plan["status"]},
        )
    stale = plan_stale_reasons(state, plan, project_dir)
    if stale:
        raise MrpError(
            ErrorCode.PLAN_STALE,
            object=plan_id,
            reason="计划已失效：" + str(stale[0]["reason"]),
            fix=["提交新版本计划并重新确认后再执行"],
            details={"plan_id": plan_id, "reasons": stale},
        )
    return plan


def list_plans(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the registered plans with their lifecycle state."""

    return [
        {
            "id": item["id"],
            "type": item["type"],
            "version": item["version"],
            "path": item["path"],
            "sha256": item["sha256"],
            "status": item["status"],
            "decision_id": item["decision_id"],
            "gate": PLAN_GATES.get(item["type"]),
            "submitted_at": item["submitted_at"],
            "confirmed_at": item["confirmed_at"],
        }
        for item in state["plans"]
    ]
