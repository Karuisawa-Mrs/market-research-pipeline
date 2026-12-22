"""mrp forecast: execute a confirmed forecast plan (Step 6, design section 8.2).

The command rechecks the confirmed plan hash, the method gate and the current
analysis track provenance before it fits anything. The Step 2 algorithms own
the numeric work:

* validate_forecast_plan_gate enforces naive baseline, 80%/95% intervals and
  explicit ARIMA/SARIMA orders;
* rolling_backtest and final_forecasts produce the comparison, final model
  details and forecast rows;
* forecast_execution_status aggregates succeeded/partial/failed and
  select_model picks a model only among successful final fits.

The result is published as one versioned forecast_results artifact. A failed
final fit or a partial run still commits that artifact with diagnostics and
disclosures, then raises the structured exit-4 error; there is no successful
envelope to mistake for a releasable forecast.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from mrp.algorithms import forecast as forecast_engine
from mrp.algorithms import forecast_models
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_file
from mrp.domain.ids import new_run_id
from mrp.domain.outcomes import normalize_status
from mrp.engine import paths as path_guard
from mrp.engine import results
from mrp.engine.commands.data import _load_dataset
from mrp.engine.lock import project_lock
from mrp.engine.state import load_state, utc_now
from mrp.engine.transaction import FileOp, run_transaction

__all__ = ["forecast_command"]


def _contract_status(value: Any) -> str:
    """Map the algorithm vocabulary ok/error onto succeeded/failed; keep partial."""

    if value == "error":
        return "failed"
    if value == "not_backtested":
        return value
    return normalize_status(value)


def _normalised_comparison(comparison: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = copy.deepcopy(comparison)
    for item in rows:
        item["status"] = _contract_status(item.get("status"))
    return rows


def _normalised_details(details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = copy.deepcopy(details)
    for item in rows:
        item["status"] = _contract_status(item.get("status"))
    return rows


def _load_future_exogenous(
    root: Path, plan_document: dict[str, Any]
) -> tuple[Any, dict[str, Any] | None]:
    """Load and record the optional future-exogenous file inside the project."""

    relative = plan_document.get("future_exogenous")
    if not relative:
        return None, None
    relative = str(relative)
    context = "预测计划的未来外生变量"
    path_guard.assert_no_dangerous_relative(relative, context)
    absolute = root / relative
    path_guard.assert_inside_project(absolute, root, context)
    path_guard.assert_no_symlink_escape(absolute, root, context)
    frame = _load_dataset(absolute)
    return frame, {
        "path": relative,
        "sha256": sha256_file(absolute),
        "rows": len(frame),
        "columns": [str(column) for column in frame.columns],
    }


def _outcome_error(
    *,
    root: Path,
    plan_id: str,
    publication: dict[str, Any],
    status: str,
    failed_models: list[dict[str, Any]],
    failed_backtests: list[dict[str, Any]],
    selected_model: str | None,
    disclosures: list[str],
) -> MrpError:
    """Build the exit-4 error after the forecast result has been committed."""

    artifact = publication["artifact"]
    model_ids = [str(item.get("id")) for item in failed_models]
    backtest_ids = [str(item.get("id")) for item in failed_backtests]
    details = {
        "status": status,
        "plan_id": plan_id,
        "artifact_id": artifact["id"],
        "artifact_path": artifact["path"],
        "artifact_sha256": artifact["sha256"],
        "selected_model": selected_model,
        "failed_models": model_ids,
        "failed_backtests": backtest_ids,
        "disclosures": list(disclosures),
        "supersedes": publication["supersedes"],
        "invalidated": publication["invalidated"],
        "stale_reviews": publication["stale_reviews"],
    }
    if status == "failed":
        code = ErrorCode.FORECAST_FINAL_FIT_FAILED
        reason = (
            "预测最终拟合全部失败：未成功模型 " + "、".join(model_ids) + "。"
            "没有可选择的模型；失败结果与诊断已登记，禁止定稿。"
        )
        fix = [
            "打开 result_path 查看每个模型的最终拟合失败原因",
            "修正模型设定或数据后提交并确认新版本预测计划，再重跑 mrp forecast",
            "全失败结果不得用于预测结论、报告或定稿",
        ]
    else:
        code = ErrorCode.EXECUTION_PARTIAL
        pieces: list[str] = []
        if model_ids:
            pieces.append("最终拟合未成功模型 " + "、".join(model_ids))
        if backtest_ids:
            pieces.append("回测未完全成功模型 " + "、".join(backtest_ids))
        reason = "预测执行部分成功：" + "；".join(pieces) + "。结果已按 partial 登记，披露要求必须进入报告。"
        fix = [
            "打开 result_path 查看失败模型/回测的诊断与披露要求",
            "修正后提交并确认新版本计划重跑；或在报告与 release 门逐项披露",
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


def forecast_command(project_dir: Path, *, plan_id: str) -> dict[str, Any]:
    """Execute a confirmed forecast plan and publish a versioned result artifact."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    plan, plan_document = results.prepare_execution(
        state, root, plan_id=plan_id, plan_type="forecast"
    )
    forecast_models.validate_forecast_plan_gate(plan_document)
    entry, report = results.resolve_result_dataset(state, root, plan_document)
    frame = _load_dataset(root / entry["path"])
    future_exog, future_exog_record = _load_future_exogenous(root, plan_document)

    methods = plan_document["methods"]
    levels = [float(level) for level in plan_document["intervals"]]
    seasonal_period = plan_document.get("seasonal_period")
    exogenous = list(plan_document.get("exogenous") or [])
    prepared = forecast_engine.prepare_series(
        frame,
        plan_document["time_column"],
        plan_document["target"],
        plan_document["frequency"],
        plan_document.get("missing_period_policy", "error"),
    )
    backtest_rows, comparison = forecast_engine.rolling_backtest(
        prepared,
        plan_document["target"],
        methods,
        plan_document["backtest"],
        seasonal_period,
        levels,
        exogenous,
    )
    forecast_rows, model_details = forecast_engine.final_forecasts(
        prepared, plan_document, future_exog
    )
    status = forecast_models.forecast_execution_status(comparison, model_details)
    selected_model = forecast_models.select_model(
        comparison,
        model_details,
        plan_document["primary_metric"],
        plan_document.get("selection_policy", "compare_only"),
    )

    comparison = _normalised_comparison(comparison)
    model_details = _normalised_details(model_details)
    failed_models = [
        {
            "id": item.get("id"),
            "type": item.get("type"),
            "status": item.get("status"),
            "error": item.get("error"),
        }
        for item in model_details
        if item.get("status") != "succeeded"
    ]
    failed_backtests = [
        {
            "id": item.get("id"),
            "type": item.get("type"),
            "status": item.get("status"),
            "failures": list(item.get("failures") or []),
        }
        for item in comparison
        if item.get("status") in {"partial", "failed"}
    ]
    disclosures = results.disclosure_lines(
        "forecast",
        status,
        failed_models=[str(item["id"]) for item in failed_models],
        failed_backtests=[str(item["id"]) for item in failed_backtests],
    )

    document: dict[str, Any] = {
        "schema_version": "2.0",
        "command": "forecast",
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
        "target": plan_document["target"],
        "time_column": plan_document["time_column"],
        "frequency": plan_document["frequency"],
        "horizon": plan_document["horizon"],
        "seasonal_period": seasonal_period,
        "intervals": levels,
        "exogenous": exogenous,
        "future_exogenous": future_exog_record,
        "primary_metric": plan_document["primary_metric"],
        "selection_policy": plan_document.get("selection_policy", "compare_only"),
        "execution_status": status,
        "selected_model": selected_model,
        "forecast_count": len(forecast_rows),
        "comparison": comparison,
        "model_details": model_details,
        "failed_models": failed_models,
        "failed_backtests": failed_backtests,
        "forecast_rows": forecast_rows,
        "backtest_rows": backtest_rows,
        "disclosures": disclosures,
        "warnings": list(disclosures),
    }

    with project_lock(root, "forecast"):
        next_state = json.loads(json.dumps(state))
        publication = results.publish_result(
            next_state,
            command="forecast",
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
            command="forecast",
            metadata={
                "plan_id": plan_id,
                "artifact_id": publication["artifact"]["id"],
                "execution_status": status,
                "selected_model": selected_model,
            },
        )

    if status != "succeeded":
        raise _outcome_error(
            root=root,
            plan_id=plan_id,
            publication=publication,
            status=status,
            failed_models=failed_models,
            failed_backtests=failed_backtests,
            selected_model=selected_model,
            disclosures=disclosures,
        )

    record = publication["artifact"]
    return {
        "project_dir": str(root),
        "plan_id": plan_id,
        "execution_status": status,
        "selected_model": selected_model,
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
