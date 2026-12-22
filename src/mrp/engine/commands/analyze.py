"""mrp analyze: execute a confirmed analysis plan (Step 6, design section 8.2).

The command binds the plan hash to its confirmed method decision, re-verifies
the plan input against the current analysis track, executes every planned
method independently, and publishes one versioned result artifact.  A method
failure never aborts the other methods; the aggregated execution status uses
the shared outcomes classifier and one of three exit paths:

* succeeded -> exit 0 and the result document is returned;
* partial   -> artifact registered, exit 4 with EXECUTION_PARTIAL;
* failed    -> failed artifact and diagnostics registered, exit 4 with
               ALL_METHODS_FAILED.

The state and the result file are committed together by the transaction
engine; a failed precondition writes nothing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.algorithms import stats as stats_engine
from mrp.algorithms.contracts import make_result, validate_result
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.ids import new_run_id
from mrp.domain.outcomes import classify_statuses
from mrp.engine import results
from mrp.engine.commands.data import _load_dataset
from mrp.engine.lock import project_lock
from mrp.engine.state import load_state, utc_now
from mrp.engine.transaction import FileOp, run_transaction

__all__ = ["analyze_command"]


def _error_record(exc: Exception, spec: dict[str, Any]) -> dict[str, Any]:
    """Turn a method-level failure into a structured diagnostic record."""

    identifier = str(spec.get("id") or "method")
    if isinstance(exc, MrpError):
        return exc.to_dict()
    return {
        "code": "METHOD_EXECUTION_ERROR",
        "object": identifier,
        "reason": f"方法执行异常（{type(exc).__name__}）：{exc}",
        "fix": ["检查该方法的参数与数据列后重新提交并确认计划"],
        "details": {"exception": type(exc).__name__, "method_id": identifier},
    }


def _run_method(
    frame: Any, spec: dict[str, Any], weight: Any
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Execute one method; a failure becomes a failed contract result, never an abort."""

    try:
        raw = stats_engine.execute_method(frame, spec, weight)
        payload = validate_result(raw)
        return payload, None
    except Exception as exc:  # noqa: BLE001 - one failed method must not abort the batch
        error = _error_record(exc, spec)
        failure = make_result(
            str(spec["id"]),
            str(spec["type"]),
            status="failed",
            error=error,
        )
        return failure, error


def _outcome_error(
    *,
    root: Path,
    plan_id: str,
    publication: dict[str, Any],
    status: str,
    failed_methods: list[str],
    disclosures: list[str],
) -> MrpError:
    """Build the exit-4 error after the result artifact has been committed."""

    artifact = publication["artifact"]
    details = {
        "status": status,
        "plan_id": plan_id,
        "artifact_id": artifact["id"],
        "artifact_path": artifact["path"],
        "artifact_sha256": artifact["sha256"],
        "failed_methods": list(failed_methods),
        "disclosures": list(disclosures),
        "supersedes": publication["supersedes"],
        "invalidated": publication["invalidated"],
        "stale_reviews": publication["stale_reviews"],
    }
    if status == "failed":
        code = ErrorCode.ALL_METHODS_FAILED
        reason = "分析方法全部失败：未成功方法 " + "、".join(failed_methods) + "。失败结果与诊断已登记，禁止定稿。"
        fix = [
            "打开 result_path 查看每个方法的失败原因并修正计划或数据",
            "提交并确认新版本分析计划后重跑 mrp analyze",
            "全失败结果不得用于结论、报告或定稿",
        ]
    else:
        code = ErrorCode.EXECUTION_PARTIAL
        reason = "分析计划部分成功：未成功方法 " + "、".join(failed_methods) + "。结果已按 partial 登记，披露要求必须进入报告。"
        fix = [
            "打开 result_path 查看失败方法及其诊断",
            "修正失败方法后提交并确认新版本计划再重跑；或在报告与 release 门逐项披露",
            "不得把 partial 结果当作完整成功结果发布",
        ]
    return MrpError(
        code,
        object=plan_id,
        reason=reason,
        fix=fix,
        details=details,
        next_command="mrp resume --dir " + str(root),
    )


def analyze_command(project_dir: Path, *, plan_id: str) -> dict[str, Any]:
    """Execute a confirmed analysis plan and publish a versioned result artifact."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    plan, plan_document = results.prepare_execution(
        state, root, plan_id=plan_id, plan_type="analysis"
    )
    entry, report = results.resolve_result_dataset(state, root, plan_document)
    frame = _load_dataset(root / entry["path"])

    method_results: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for spec in plan_document["methods"]:
        payload, error = _run_method(frame, spec, plan_document.get("weight"))
        method_results.append(payload)
        if error is not None:
            failures.append({"method_id": str(spec["id"]), "error": error})
    status = classify_statuses(item["status"] for item in method_results)
    failed_methods = [
        item["method_id"] for item in method_results if item["status"] != "succeeded"
    ]
    disclosures = results.disclosure_lines(
        "analyze", status, failed_methods=failed_methods
    )
    warnings: list[str] = []
    for item in method_results:
        warnings.extend(item.get("warnings") or [])
    warnings.extend(disclosures)
    warnings = list(dict.fromkeys(warnings))

    document: dict[str, Any] = {
        "schema_version": "2.0",
        "command": "analyze",
        "generated_at": utc_now(),
        "run_id": new_run_id(),
        "plan": {
            "id": plan["id"],
            "type": plan["type"],
            "version": plan["version"],
            "path": plan["path"],
            "sha256": plan["sha256"],
            "decision_id": plan.get("decision_id"),
            "decision_digest": plan.get("decision_digest"),
        },
        "input": {
            "id": entry["id"],
            "path": entry["path"],
            "sha256": entry["sha256"],
            "origin": entry["origin"],
            "provenance_chain": list(report.provenance_chain),
            "release_class": report.release_class,
        },
        "track": {
            "track": report.track,
            "origin": report.origin,
            "release_class": report.release_class,
        },
        "inference_scope": plan_document["inference_scope"],
        "multiplicity_disclosure": plan_document.get("multiplicity_disclosure"),
        "execution_status": status,
        "failed_methods": failed_methods,
        "methods": method_results,
        "failures": failures,
        "disclosures": disclosures,
        "warnings": warnings,
    }

    with project_lock(root, "analyze"):
        next_state = json.loads(json.dumps(state))
        publication = results.publish_result(
            next_state,
            command="analyze",
            plan=plan,
            dataset=entry,
            report=report.to_dict(),
            document=document,
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        run_transaction(
            root,
            state,
            [
                FileOp(
                    target=publication["relative_path"],
                    content=publication["content"],
                )
            ],
            next_state,
            command="analyze",
            metadata={
                "plan_id": plan_id,
                "artifact_id": publication["artifact"]["id"],
                "execution_status": status,
            },
        )

    if status != "succeeded":
        raise _outcome_error(
            root=root,
            plan_id=plan_id,
            publication=publication,
            status=status,
            failed_methods=failed_methods,
            disclosures=disclosures,
        )

    record = publication["artifact"]
    return {
        "project_dir": str(root),
        "plan_id": plan_id,
        "execution_status": status,
        "artifact": record,
        "result_path": record["path"],
        "result_sha256": record["sha256"],
        "supersedes": publication["supersedes"],
        "invalidated": publication["invalidated"],
        "stale_reviews": publication["stale_reviews"],
        "release_status_before": publication["release_status_before"],
        "release_status_after": publication["release_status_after"],
        "result": json.loads(publication["content"].decode("utf-8")),
    }
