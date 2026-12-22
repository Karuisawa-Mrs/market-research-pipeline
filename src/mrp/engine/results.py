"""Execution results and artifact publication shared by analyze and forecast (Step 6).

The executor builds one structured result document per run and publishes it as the
single primary result artifact.  This module owns the repeated parts:

* reading a confirmed plan and its method gate;
* binding the plan input to the current analysis track through the provenance gate;
* normalising result documents to strict JSON;
* superseding the previous result of the same command and invalidating everything
  that depended on it;
* the disclosure lines required when a run is only partial or failed.

Nothing here writes files.  The caller passes the staged document to the
transaction engine together with the next state, so the artifact file and the
state commit point move together.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_bytes
from mrp.domain.ids import new_run_id, next_id
from mrp.engine import gates as gate_engine
from mrp.engine import invalidation, provenance, registry
from mrp.engine import plans as plan_engine
from mrp.engine.outcomes import ArtifactStatus

__all__ = [
    "RESULT_ARTIFACT_KINDS",
    "disclosure_lines",
    "json_safe",
    "prepare_execution",
    "publish_result",
    "resolve_result_dataset",
]

#: The primary result artifact kind for each execution command.
RESULT_ARTIFACT_KINDS: dict[str, str] = {
    "analyze": "analysis_results",
    "forecast": "forecast_results",
}

#: Statuses that still claim to be a result the current analysis may rely on.
_OLD_RESULT_STATUSES = frozenset(
    {ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value, ArtifactStatus.FAILED.value}
)

#: Artifact statuses that are already history and must not be rewritten again.
_HISTORY_STATUSES = frozenset(
    {ArtifactStatus.INVALIDATED.value, ArtifactStatus.SUPERSEDED.value}
)


def json_safe(value: Any) -> Any:
    """Return a strict-JSON-serialisable copy of a result value.

    numpy/pandas scalars are unwrapped, paths become strings, tuples become lists,
    and non-finite floats become null so the document never contains NaN or
    Infinity (which strict JSON consumers would reject).
    """

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return json_safe(item())
        except (TypeError, ValueError):
            pass
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        try:
            return json_safe(tolist())
        except (TypeError, ValueError):
            pass
    return str(value)


def _execution_error(
    code: ErrorCode,
    *,
    object_name: str,
    reason: str,
    fix: Sequence[str],
    details: Mapping[str, Any] | None = None,
) -> MrpError:
    return MrpError(code, object=object_name, reason=reason, fix=list(fix), details=details)


def prepare_execution(
    state: dict[str, Any],
    project_dir: Path,
    *,
    plan_id: str,
    plan_type: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return a confirmed, unmodified plan and its document for execution.

    The plan hash and the decision digest are rechecked by
    ``require_confirmed_plan``; the method gate is re-derived from the decision
    records instead of trusting the plan confirmation time only.
    """

    root = Path(project_dir).resolve()
    plan = plan_engine.require_confirmed_plan(state, plan_id, root)
    if plan["type"] != plan_type:
        raise _execution_error(
            ErrorCode.INVALID_ARGUMENT,
            object_name=plan_id,
            reason=f"该命令只能执行 {plan_type} 计划，而 {plan_id} 的类型是 {plan['type']}",
            fix=[
                "用 mrp plan list --dir <project> 查看计划类型与标识",
                "为该命令提交并确认一份同类型的计划后重试",
            ],
            details={"plan_id": plan_id, "plan_type": plan["type"], "expected_type": plan_type},
        )
    gate_engine.require_gate_confirmed(state, "method")
    path = root / plan["path"]
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise _execution_error(
            ErrorCode.PLAN_STALE,
            object_name=plan_id,
            reason="已确认计划文件缺失：" + plan["path"],
            fix=["提交新版本计划并重新确认"],
        ) from exc
    except json.JSONDecodeError as exc:
        raise _execution_error(
            ErrorCode.INVALID_JSON,
            object_name=plan["path"],
            reason="计划文件不是合法 JSON：" + str(exc),
            fix=["重新提交该计划版本"],
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    except OSError as exc:
        raise _execution_error(
            ErrorCode.PERMISSION_DENIED,
            object_name=str(path),
            reason="无法读取计划文件：" + str(exc),
            fix=["检查文件权限后重试"],
        ) from exc
    if not isinstance(document, dict):
        raise _execution_error(
            ErrorCode.INVALID_JSON,
            object_name=plan["path"],
            reason="计划文件必须是一个 JSON 对象",
            fix=["重新提交该计划版本"],
        )
    return plan, document


def resolve_result_dataset(
    state: dict[str, Any],
    project_dir: Path,
    document: Mapping[str, Any],
) -> tuple[dict[str, Any], Any]:
    """Bind the plan input to the current analysis track and verify its chain.

    Unlike ``provenance.resolve_dataset(relative_path=...)`` this helper never
    falls back to the current track dataset when the plan names an unregistered
    path: the plan must point at the very input the provenance check verifies.
    """

    root = Path(project_dir).resolve()
    input_path = str(document.get("input", ""))
    entry = next((item for item in state["inputs"] if item["path"] == input_path), None)
    if entry is None:
        raise _execution_error(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            object_name=input_path or "plan input",
            reason="计划引用的输入未登记：" + str(input_path),
            fix=[
                "用 mrp inspect --dir <project> --input <file> --origin real 登记该输入",
                "把计划中的 input 改为已登记输入的 path 后重新确认计划",
            ],
            details={"input": input_path},
        )
    resolved = provenance.resolve_dataset(state, dataset_input_id=entry["id"])
    report = provenance.verify_dataset(
        state,
        root,
        dataset_input_id=resolved["id"],
        release_class=state["release"].get("release_class"),
        object_name=input_path,
    )
    return resolved, report


def disclosure_lines(
    command: str,
    status: str,
    *,
    failed_methods: Sequence[str] = (),
    failed_models: Sequence[str] = (),
    failed_backtests: Sequence[str] = (),
) -> list[str]:
    """Return the disclosure requirements attached to a non-success outcome."""

    if status == "succeeded":
        return []
    methods = "、".join(failed_methods) or "（未列出）"
    models = "、".join(failed_models) or "（未列出）"
    backtests = "、".join(failed_backtests) or "（未列出）"
    lines: list[str] = []
    if command == "analyze":
        if status == "partial":
            lines.append(
                "分析方法部分失败：未成功方法 " + methods
                + "。已登记 partial 结果；报告必须逐项披露失败方法、失败原因及其限制，"
                "该结果不得视为完整成功结果。"
            )
        elif status == "failed":
            lines.append(
                "分析方法全部失败：未成功方法 " + methods
                + "。已登记 failed 结果与失败诊断；禁止据此生成结论、报告或定稿。"
            )
        return lines
    if command == "forecast":
        if status == "failed":
            lines.append(
                "预测最终拟合全部失败：未成功模型 " + models
                + "。未选出任何模型；已登记 failed 结果与失败诊断，禁止据此生成预测结论、报告或定稿。"
            )
            return lines
        if failed_models:
            lines.append(
                "预测最终拟合部分失败：未成功模型 " + models
                + "。已登记 partial 结果；仅最终拟合成功的模型可被选择，"
                "报告必须披露这些失败模型及其诊断。"
            )
        if failed_backtests:
            lines.append(
                "预测回测部分失败：受影响模型 " + backtests
                + "（部分滚动原点失败）。执行状态为 partial；报告必须披露回测失败范围与原因。"
            )
        return lines
    return lines


def publish_result(
    state: dict[str, Any],
    *,
    command: str,
    plan: Mapping[str, Any],
    dataset: Mapping[str, Any],
    report: Mapping[str, Any],
    document: Mapping[str, Any],
) -> dict[str, Any]:
    """Register the run result and supersede the previous result of the same kind.

    Superseded artifacts stay in the registry as history.  Artifacts that
    depended on an old result are invalidated; reviews bound to them become
    stale and a verified/finalized release falls back to in_progress.  The
    function only mutates ``state``; the caller stages the returned content in
    the same transaction as the state commit.
    """

    if command not in RESULT_ARTIFACT_KINDS:
        raise ValueError("未知的结果执行命令：" + str(command))
    kind = RESULT_ARTIFACT_KINDS[command]
    status = str(document.get("execution_status"))
    if status not in _OLD_RESULT_STATUSES:
        raise ValueError("结果状态必须是 succeeded、partial 或 failed：" + status)

    previous = [
        item
        for item in state["artifacts"]
        if item["kind"] == kind and item["status"] in _OLD_RESULT_STATUSES
    ]
    previous_ids = [item["id"] for item in previous]
    supersedes = previous_ids[-1] if previous_ids else None
    artifact_id = next_id("artifact", [item["id"] for item in state["artifacts"]])
    relative_path = f"artifacts/{artifact_id}-{kind}.json"

    payload = dict(document)
    payload.setdefault("run_id", new_run_id())
    payload["artifact_id"] = artifact_id
    payload["artifact_path"] = relative_path
    payload["supersedes"] = supersedes
    content = (
        json.dumps(json_safe(payload), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    digest = sha256_bytes(content)

    downstream = invalidation.downstream_of(state, previous_ids) if previous_ids else []
    downstream_set = set(downstream)
    invalidatable = [
        item["id"] for item in state["artifacts"] if item["id"] in downstream_set
        and item["status"] not in _HISTORY_STATUSES
    ]
    for item in previous:
        item["status"] = ArtifactStatus.SUPERSEDED.value
    invalidated = invalidation.invalidate_artifacts(
        state,
        invalidatable,
        cause="新结果 " + artifact_id + " 取代旧结果",
        cause_ref=artifact_id,
    ) if invalidatable else []
    stale = invalidation.stale_reviews_for(state, [*previous_ids, *invalidatable])
    release_before = state["release"]["status"]
    if previous_ids or invalidatable:
        invalidation.apply_release_fallback(state)

    record = registry.register_artifact(
        state,
        kind=kind,
        relative_path=relative_path,
        sha256=digest,
        bytes_count=len(content),
        command=command,
        plan_id=str(plan["id"]),
        app_version=__version__,
        run_id=str(payload["run_id"]),
        inputs=[{"ref": str(dataset["id"]), "sha256": str(dataset["sha256"])}],
        provenance={
            "track": str(report["track"]),
            "origin": report.get("origin"),
            "chain": [str(dataset["id"]), *[str(item) for item in report.get("provenance_chain") or []]],
        },
        supersedes=supersedes,
        status=status,
    )
    if record["id"] != artifact_id:
        raise RuntimeError("产物标识分配不一致：" + record["id"] + " != " + artifact_id)
    return {
        "artifact": record,
        "content": content,
        "relative_path": relative_path,
        "sha256": digest,
        "supersedes": supersedes,
        "invalidated": invalidated,
        "stale_reviews": stale,
        "release_status_before": release_before,
        "release_status_after": state["release"]["status"],
    }
