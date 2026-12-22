"""Deterministic report model builder (Step 8, design section 7.1, 7.4).

Reads only current, hash-verified result artifacts bound to the active track
via ``provenance.check_result_bindings``. Builds a strict Schema 2.0
``report_model`` containing every number, table, figure descriptor, source
hash, active limitation and allowed literal number. Nothing here writes files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import canonical_sha256, sha256_file
from mrp.engine import provenance
from mrp.engine.outcomes import ArtifactStatus
from mrp.engine.registry import find_artifact, find_plan
from mrp.engine.results import RESULT_ARTIFACT_KINDS, json_safe
from mrp.engine.schemas import REPORT_MODEL_SCHEMA, REPORT_SPEC_SCHEMA, validate_document
from mrp.engine.state import utc_now

__all__ = [
    "build_report_model",
    "load_report_spec",
    "validate_descriptor_labels",
    "validate_reader_label",
]

_RESULT_KINDS = frozenset(RESULT_ARTIFACT_KINDS.values())

_BARE_GENERIC_LABELS = frozenset(
    {
        "count",
        "frequency",
        "value",
        "score",
        "index",
        "variable",
        "metric",
        "residual",
    }
)
_BARE_PREFIXES = ("forecast:", "histogram:", "plot:", "chart:")
_SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")


def read_json_object(path: Path, *, label: str) -> dict[str, Any]:
    """Read a JSON object from disk with structured boundary errors."""

    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(target),
            reason=f"{label}不存在：{target}",
            fix=[f"确认文件路径并重新提供{label}"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(target),
            reason=f"无法读取{label}：{exc}",
            fix=["检查文件权限后重试"],
        ) from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(target),
            reason=f"{label}不是合法 JSON：{exc}",
            fix=["修正 JSON 语法后重试"],
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    if not isinstance(document, dict):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=str(target),
            reason=f"{label}必须是 JSON 对象",
            fix=[f"把{label}写成一个 JSON 对象"],
        )
    return document


def load_report_spec(spec_file: Path) -> dict[str, Any]:
    """Load and schema-validate a ``report-spec.json`` file."""

    document = read_json_object(spec_file, label="report-spec 文件")
    validate_document(document, REPORT_SPEC_SCHEMA)
    return document


def validate_reader_label(label: Any, *, object_name: str, field_name: str) -> str:
    """Reject empty, bare default or raw snake_case internal labels (section 7.4)."""

    if not isinstance(label, str) or not label.strip():
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=object_name,
            reason=f"{field_name} 不能为空，必须提供面向读者的标题或标签",
            fix=[f"在 report-spec.json 中为 {object_name} 补齐 {field_name}"],
        )
    text = label.strip()
    lowered = text.lower()
    if lowered in _BARE_GENERIC_LABELS:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=object_name,
            reason=f"{field_name} 使用了裸英文默认标签“{text}”，不符合读者表达要求",
            fix=[f"在 report-spec.json 中将 {field_name} 替换为带中文说明和单位（如适用）的标签"],
            details={"field": field_name, "value": text},
        )
    if any(lowered.startswith(prefix) for prefix in _BARE_PREFIXES):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=object_name,
            reason=f"{field_name} 使用了内部默认前缀标题“{text}”，不符合读者表达要求",
            fix=[f"在 report-spec.json 中将 {field_name} 改为面向读者的中文标题"],
            details={"field": field_name, "value": text},
        )
    if _SNAKE_CASE_RE.fullmatch(text):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=object_name,
            reason=f"{field_name} 直接暴露了内部变量名“{text}”，不符合读者表达要求",
            fix=[f"在 report-spec.json 中为 {object_name} 提供中文标签映射以替换“{text}”"],
            details={"field": field_name, "value": text},
        )
    return text


def validate_descriptor_labels(
    tables: Sequence[Mapping[str, Any]],
    figures: Sequence[Mapping[str, Any]],
) -> None:
    """Validate reader-facing metadata on every table and figure descriptor."""

    for table in tables:
        table_id = str(table.get("id") or "table")
        validate_reader_label(table.get("title"), object_name=f"table:{table_id}", field_name="title")
        columns = table.get("columns")
        if not isinstance(columns, list) or not columns:
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=f"table:{table_id}",
                reason="表格缺少列名定义",
                fix=[f"在 report-spec.json 的 table_descriptors.{table_id} 中提供列名"],
            )
        for index, column in enumerate(columns):
            validate_reader_label(
                column,
                object_name=f"table:{table_id}",
                field_name=f"columns[{index}]",
            )
        if not isinstance(table.get("source"), str) or not str(table["source"]).strip():
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=f"table:{table_id}",
                reason="表格缺少来源说明（source）",
                fix=[f"在 report-spec.json 的 table_descriptors.{table_id} 中补充 source"],
            )

    for figure in figures:
        figure_id = str(figure.get("id") or "figure")
        obj = f"figure:{figure_id}"
        for field_name in ("title", "caption", "x_label", "y_label"):
            validate_reader_label(figure.get(field_name), object_name=obj, field_name=field_name)
        for unit_field in ("x_unit", "y_unit"):
            if not isinstance(figure.get(unit_field), str) or not str(figure[unit_field]).strip():
                raise MrpError(
                    ErrorCode.INVALID_ARGUMENT,
                    object=obj,
                    reason=f"图描述符缺少单位说明（{unit_field}）",
                    fix=[f"在 report-spec.json 的 figures 中为 {figure_id} 填写 {unit_field}（无量纲可写“无量纲”或“分”）"],
                    details={"field": unit_field},
                )
        denominator = figure.get("denominator")
        if isinstance(denominator, bool) or not isinstance(denominator, int) or denominator < 0:
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=obj,
                reason="图描述符缺少合法的分母/样本量（denominator）",
                fix=[f"在 report-spec.json 的 figures 中为 {figure_id} 填写非负整数 denominator"],
            )
        if not isinstance(figure.get("source"), str) or not str(figure["source"]).strip():
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=obj,
                reason="图描述符缺少来源说明（source）",
                fix=[f"在 report-spec.json 的 figures 中为 {figure_id} 补充 source"],
            )


def _resolve_result_artifacts(
    state: dict[str, Any],
    spec: Mapping[str, Any],
) -> list[dict[str, Any]]:
    explicit = spec.get("result_artifact_ids")
    if explicit is not None:
        ids = [str(item) for item in explicit]
        if not ids:
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object="result_artifact_ids",
                reason="report-spec 中的 result_artifact_ids 不能为空",
                fix=["填入至少一个当前有效的 AR-xxx 结果产物 id，或省略该字段由执行器自动选取"],
            )
    else:
        ids = [
            item["id"]
            for item in state["artifacts"]
            if item["kind"] in _RESULT_KINDS
            and item["status"] in (ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value)
        ]
        if not ids:
            failed = [
                item["id"]
                for item in state["artifacts"]
                if item["kind"] in _RESULT_KINDS and item["status"] == ArtifactStatus.FAILED.value
            ]
            if failed:
                raise MrpError(
                    ErrorCode.PROVENANCE_TRACK_CONFLICT,
                    object="report compose",
                    reason="当前仅存在失败的结果产物（" + "、".join(failed) + "），禁止据此生成报告",
                    fix=[
                        "先修正计划或数据并重跑 mrp analyze / mrp forecast 取得成功或可披露的 partial 结果",
                        "若确认需中止发布，请保留失败记录并在 resume 中查看诊断",
                    ],
                    details={"failed_artifacts": failed},
                )
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object="report compose",
                reason="项目中没有当前有效的分析或预测结果产物，无法组合报告",
                fix=[
                    "先运行 mrp analyze --dir <project> --plan <PL-id> 或 mrp forecast --dir <project> --plan <PL-id>",
                    "或在 report-spec.json 中显式指定 result_artifact_ids",
                ],
            )

    release_class = state["release"].get("release_class")
    provenance.check_result_bindings(
        state,
        artifact_ids=ids,
        release_class=release_class,
        object_name="report compose",
    )

    artifacts: list[dict[str, Any]] = []
    origins: set[str] = set()
    for artifact_id in ids:
        artifact = find_artifact(state, artifact_id)
        if artifact is None:  # pragma: no cover - guarded by check_result_bindings
            continue
        origin = (artifact.get("provenance") or {}).get("origin")
        if origin in ("real", "simulated"):
            origins.add(str(origin))
        artifacts.append(artifact)
    if len(origins) > 1:
        raise MrpError(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            object="report compose",
            reason="同一份报告不能同时引用真实轨与模拟轨的结果产物",
            fix=[
                "在 report-spec.json 的 result_artifact_ids 中只保留同一数据轨的结果产物",
                "分轨项目请分别为 evidence 与 rehearsal 交付各生成一份报告",
            ],
            details={"origins": sorted(origins), "artifact_ids": ids},
        )
    return artifacts


def _load_verified_artifact_json(root: Path, artifact: Mapping[str, Any]) -> dict[str, Any]:
    relative = str(artifact["path"])
    path = root / relative
    if not path.is_file():
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(artifact["id"]),
            reason=f"结果产物文件缺失：{relative}",
            fix=["从备份恢复该产物或重跑对应执行命令"],
            details={"artifact_id": artifact["id"], "path": relative, "problem": "missing"},
        )
    actual_sha = sha256_file(path)
    expected_sha = str(artifact["sha256"])
    if actual_sha != expected_sha:
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(artifact["id"]),
            reason=f"结果产物文件哈希与登记值不一致：{relative}",
            fix=["不要手工修改产物文件；请重跑对应执行命令生成新版本"],
            details={
                "artifact_id": artifact["id"],
                "path": relative,
                "expected_sha256": expected_sha,
                "actual_sha256": actual_sha,
            },
        )
    return read_json_object(path, label=f"结果产物 {artifact['id']}")


def _apply_table_override(
    table: Mapping[str, Any],
    *,
    table_id: str,
    default_source: str,
    overrides: Mapping[str, Any],
) -> dict[str, Any]:
    raw_override = overrides.get(table_id)
    if raw_override is None and ":" in table_id:
        raw_override = overrides.get(table_id.split(":", 1)[1])
    override = raw_override if isinstance(raw_override, Mapping) else {}

    title = override.get("title") or table.get("title") or ""
    raw_columns = [str(col) for col in (table.get("columns") or [])]
    if "columns" in override:
        columns = [str(col) for col in override["columns"]]
    else:
        col_labels = override.get("column_labels") or {}
        columns = [str(col_labels.get(col, col)) for col in raw_columns]
    rows = json_safe(table.get("rows") or [])
    note = override["note"] if "note" in override else table.get("caption")
    source = str(override.get("source") or table.get("source") or default_source)
    result: dict[str, Any] = {
        "id": table_id,
        "title": str(title).strip(),
        "columns": columns,
        "rows": rows,
        "source": source,
    }
    if note is not None:
        result["note"] = str(note)
    return result


def _failure_reason_from_error(error: Any, warnings: Sequence[str] = ()) -> str | None:
    if isinstance(error, Mapping) and error.get("reason"):
        return str(error["reason"])
    if isinstance(error, str) and error.strip():
        return error.strip()
    if warnings:
        return "；".join(str(item) for item in warnings)
    return None


def _extract_analyze_entries(
    artifact: Mapping[str, Any],
    payload: Mapping[str, Any],
    overrides: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    artifact_id = str(artifact["id"])
    results: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    for method in payload.get("methods") or []:
        method_id = str(method.get("method_id") or "method")
        status = str(method.get("status") or "succeeded")
        warnings = [str(item) for item in (method.get("warnings") or [])]
        failure_reason = None
        if status != "succeeded":
            failure_reason = _failure_reason_from_error(method.get("error"), warnings) or "未提供失败原因"
        results.append(
            {
                "id": f"{artifact_id}:{method_id}",
                "method": str(method.get("method") or method_id),
                "status": status,
                "failure_reason": failure_reason,
                "values": json_safe(
                    {
                        "artifact_id": artifact_id,
                        "method_id": method_id,
                        "estimates": method.get("estimates") or [],
                        "diagnostics": method.get("diagnostics") or {},
                        "warnings": warnings,
                    }
                ),
                "sample": json_safe(method.get("sample")),
            }
        )
        for table in method.get("tables") or []:
            raw_tid = str(table.get("id") or f"{method_id}_table")
            tid = f"{artifact_id}:{raw_tid}"
            tables.append(
                _apply_table_override(
                    table,
                    table_id=tid,
                    default_source=f"{artifact_id}:{method_id}",
                    overrides=overrides,
                )
            )
    return results, tables


def _extract_forecast_entries(
    artifact: Mapping[str, Any],
    payload: Mapping[str, Any],
    overrides: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    artifact_id = str(artifact["id"])
    selected_model = payload.get("selected_model")
    comparison_rows = list(payload.get("comparison") or [])
    comparison_by_id = {str(item.get("id")): item for item in comparison_rows}
    model_details = list(payload.get("model_details") or [])
    forecast_rows = list(payload.get("forecast_rows") or [])
    backtest_rows = list(payload.get("backtest_rows") or [])

    def row_model_id(row: Mapping[str, Any]) -> str:
        for key in ("method_id", "model_id", "model"):
            if row.get(key) is not None:
                return str(row[key])
        return ""

    def row_period(row: Mapping[str, Any]) -> Any:
        for key in ("period", "timestamp", "date", "forecast_period"):
            value = row.get(key)
            if value is not None:
                text = str(value)
                return text[:10] if "T" in text and len(text) >= 10 else text
        return row.get("horizon_step")

    results: list[dict[str, Any]] = []
    for detail in model_details:
        model_id = str(detail.get("id") or "model")
        model_type = str(detail.get("type") or model_id)
        comp = comparison_by_id.get(model_id) or {}
        final_status = str(detail.get("status") or "succeeded")
        bt_status = str(comp.get("status") or "not_backtested")
        if final_status == "failed":
            status = "failed"
        elif final_status == "partial" or bt_status in ("partial", "failed"):
            status = "partial"
        else:
            status = "succeeded"

        reasons: list[str] = []
        final_reason = _failure_reason_from_error(detail.get("error"))
        if final_reason:
            reasons.append(final_reason)
        for fail in comp.get("failures") or []:
            if isinstance(fail, Mapping) and fail.get("error"):
                reasons.append(str(fail["error"]))
            elif fail:
                reasons.append(str(fail))
        failure_reason = "；".join(reasons) if status != "succeeded" and reasons else None
        if status != "succeeded" and not failure_reason:
            failure_reason = "未提供失败原因"

        model_forecasts = [row for row in forecast_rows if row_model_id(row) == model_id]
        model_backtests = [row for row in backtest_rows if row_model_id(row) == model_id]
        results.append(
            {
                "id": f"{artifact_id}:{model_id}",
                "method": model_type,
                "status": status,
                "failure_reason": failure_reason,
                "values": json_safe(
                    {
                        "artifact_id": artifact_id,
                        "model_id": model_id,
                        "selected": selected_model == model_id,
                        "backtest_status": bt_status,
                        "primary_metric": payload.get("primary_metric"),
                        "metrics": {
                            key: comp.get(key)
                            for key in ("mae", "rmse", "mape", "mase", "coverage_80", "coverage_95")
                            if key in comp
                        },
                        "forecasts": model_forecasts,
                        "settings": detail.get("model_settings"),
                    }
                ),
                "sample": {
                    "n": len(model_forecasts),
                    "denominator": len(model_backtests),
                    "weighted": False,
                },
            }
        )

    tables: list[dict[str, Any]] = []
    if comparison_rows:
        comp_table = {
            "id": f"{artifact_id}:comparison",
            "title": f"预测模型回测比较表（{artifact_id}）",
            "columns": ["模型标识", "模型类型", "回测状态", "MAE", "RMSE", "MAPE", "MASE"],
            "rows": [
                [
                    row.get("id"),
                    row.get("type"),
                    row.get("status"),
                    row.get("mae"),
                    row.get("rmse"),
                    row.get("mape"),
                    row.get("mase"),
                ]
                for row in comparison_rows
            ],
            "source": artifact_id,
            "caption": f"主指标：{payload.get('primary_metric')}；入选模型：{selected_model or '无'}",
        }
        tables.append(
            _apply_table_override(
                comp_table,
                table_id=f"{artifact_id}:comparison",
                default_source=artifact_id,
                overrides=overrides,
            )
        )
    if forecast_rows:
        level_keys = sorted(
            {
                key
                for row in forecast_rows
                for key in row.keys()
                if key.startswith("lower_") or key.startswith("upper_")
            }
        )
        base_cols = ["模型标识", "预测期", "预测值"]
        extra_labels = {
            key: ("下界 " if key.startswith("lower_") else "上界 ") + key.split("_", 1)[1] + "%"
            for key in level_keys
        }
        fc_table = {
            "id": f"{artifact_id}:forecast",
            "title": f"最终预测结果表（{artifact_id}）",
            "columns": [*base_cols, *(extra_labels[key] for key in level_keys)],
            "rows": [
                [
                    row_model_id(row),
                    row_period(row),
                    row["point"] if "point" in row else row.get("forecast"),
                    *(row.get(key) for key in level_keys),
                ]
                for row in forecast_rows
            ],
            "source": artifact_id,
            "caption": f"目标变量与预测步长：{payload.get('horizon')} 期；入选模型：{selected_model or '无'}",
        }
        tables.append(
            _apply_table_override(
                fc_table,
                table_id=f"{artifact_id}:forecast",
                default_source=artifact_id,
                overrides=overrides,
            )
        )
    return results, tables


def _collect_sources(
    state: dict[str, Any],
    artifacts: Sequence[Mapping[str, Any]],
    *,
    release_class: str | None,
) -> dict[str, Any]:
    inputs_by_id = {item["id"]: item for item in state["inputs"]}
    input_refs: dict[str, dict[str, str]] = {}
    plan_refs: dict[str, dict[str, str]] = {}
    artifact_refs: list[dict[str, str]] = []
    chain: list[str] = []

    for artifact in artifacts:
        artifact_refs.append({"ref": str(artifact["id"]), "sha256": str(artifact["sha256"])})
        for inp in artifact.get("inputs") or []:
            ref = str(inp["ref"])
            reg = inputs_by_id.get(ref)
            origin = str(reg["origin"]) if reg is not None else "unknown"
            input_refs.setdefault(
                ref,
                {
                    "ref": ref,
                    "sha256": str(inp["sha256"]),
                    "origin": origin,
                },
            )
        plan_id = (artifact.get("produced_by") or {}).get("plan_id")
        if plan_id:
            plan = find_plan(state, str(plan_id))
            if plan is not None:
                plan_refs.setdefault(
                    str(plan["id"]),
                    {"ref": str(plan["id"]), "sha256": str(plan["sha256"])},
                )
        for item in (artifact.get("provenance") or {}).get("chain") or []:
            text = str(item)
            if text not in chain:
                chain.append(text)

    return {
        "inputs": list(input_refs.values()),
        "plans": list(plan_refs.values()),
        "artifacts": artifact_refs,
        "provenance_chain": chain,
        "release_class": release_class,
    }


def _derive_origin(artifacts: Sequence[Mapping[str, Any]]) -> str:
    origins = {
        str((item.get("provenance") or {}).get("origin") or "unknown")
        for item in artifacts
    }
    if not origins:
        return "unknown"
    if origins == {"real"}:
        return "real"
    if origins == {"simulated"}:
        return "simulated"
    if origins <= {"real", "simulated"}:
        return "mixed"
    return "unknown"


def build_report_model(
    project_dir: Path,
    state: dict[str, Any],
    spec: Mapping[str, Any],
    *,
    generated_at: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Build and schema-validate the deterministic ``report_model``.

    Returns ``(report_model, selected_artifacts)``. Raises structured errors on
    provenance conflicts, hash mismatches, invalid descriptors or schema errors.
    """

    root = Path(project_dir).resolve()
    artifacts = _resolve_result_artifacts(state, spec)
    overrides = spec.get("table_descriptors") or {}

    results: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    for artifact in artifacts:
        payload = _load_verified_artifact_json(root, artifact)
        kind = str(artifact["kind"])
        if kind == "analysis_results":
            r_items, t_items = _extract_analyze_entries(artifact, payload, overrides)
        elif kind == "forecast_results":
            r_items, t_items = _extract_forecast_entries(artifact, payload, overrides)
        else:  # pragma: no cover - guarded by _RESULT_KINDS
            continue
        results.extend(r_items)
        tables.extend(t_items)

    figures = [json_safe(item) for item in (spec.get("figures") or [])]
    validate_descriptor_labels(tables, figures)

    data_origin = _derive_origin(artifacts)
    release_class = state["release"].get("release_class")
    if release_class is None:
        if data_origin == "real":
            release_class = "evidence"
        elif data_origin == "simulated":
            release_class = "rehearsal"

    sources = _collect_sources(state, artifacts, release_class=release_class)
    limitations = [
        {"ref": str(item["id"]), "text": str(item["text"])}
        for item in state.get("limitations") or []
        if item.get("status") == "active"
    ]
    allowed_numbers = [
        {
            "value": str(item["value"]),
            "source": str(item["source"]),
            "reason": str(item["reason"]),
        }
        for item in (spec.get("allowed_numbers") or [])
    ]

    model_body: dict[str, Any] = {
        "schema_version": "2.0",
        "meta": {
            "title": str(spec.get("title") or state["title"]),
            "profile": str(spec.get("profile") or state["audience_profile"]),
            "release_class": release_class,
            "data_origin": data_origin,
            "generated_at": generated_at or utc_now(),
            "software_version": __version__,
        },
        "results": json_safe(results),
        "tables": json_safe(tables),
        "figures": json_safe(figures),
        "sources": json_safe(sources),
        "limitations": json_safe(limitations),
        "allowed_numbers": allowed_numbers,
    }
    model_body["snapshot_sha256"] = canonical_sha256(model_body)
    validate_document(model_body, REPORT_MODEL_SCHEMA)
    return model_body, artifacts
