"""Rolling-origin backtest, final forecast and model comparison (pure).

Migrated from fix-batch1 ``scripts/mrp_core/forecast.py``. The numeric behaviour
is unchanged: the same metric formulas, the same rolling-origin schedule, the
same residual interval approximation and the same selection policy. What changes
is the boundary: no project paths, no file writes, no state access, and every
failure is a structured v2 error object instead of a bare exception message.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from mrp.algorithms.forecast_models import (
    fit_model,
    forecast_execution_status,
    model_settings,
    residual_intervals,
    select_model,
    validate_forecast_plan_gate,
)
from mrp.domain.errors import ErrorCode, MrpError

SUCCESS_STATUSES = frozenset({"ok", "succeeded"})


def _input_error(reason: str, *, object_: str, fix: list[str] | None = None) -> MrpError:
    return MrpError(
        ErrorCode.INVALID_ARGUMENT,
        object=object_,
        reason=reason,
        fix=fix or [],
    )


def metrics(actual: np.ndarray, predicted: np.ndarray, scale: float) -> dict[str, float | None]:
    """MAE, RMSE, MAPE and MASE for one rolling-origin backtest."""
    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)
    errors = actual - predicted
    mae = float(np.mean(np.abs(errors)))
    rmse = float(np.sqrt(np.mean(errors**2)))
    nonzero = np.abs(actual) > np.finfo(float).eps
    mape = (
        float(np.mean(np.abs(errors[nonzero] / actual[nonzero])) * 100) if nonzero.any() else None
    )
    mase = float(mae / scale) if scale > 0 else None
    return {"mae": mae, "rmse": rmse, "mape": mape, "mase": mase}


def prepare_series(
    frame: pd.DataFrame,
    time_column: str,
    target: str,
    frequency: str,
    missing_policy: str,
) -> pd.DataFrame:
    """Type-check, sort and reindex a forecast target series onto a regular index."""
    missing = [column for column in (time_column, target) if column not in frame.columns]
    if missing:
        raise _input_error(
            f"Forecast plan references missing columns: {', '.join(missing)}",
            object_="forecast plan input",
            fix=["核对数据集列名与计划中的 time_column / target 是否一致。"],
        )
    prepared = frame.copy()
    prepared[time_column] = pd.to_datetime(prepared[time_column], errors="coerce")
    prepared[target] = pd.to_numeric(prepared[target], errors="coerce")
    prepared = prepared.dropna(subset=[time_column]).sort_values(time_column)
    if prepared[time_column].duplicated().any():
        raise _input_error(
            "Time column contains duplicate periods",
            object_=time_column,
            fix=["合并重复时间期的记录后重跑。"],
        )
    prepared = prepared.set_index(time_column)
    full_index = pd.date_range(prepared.index.min(), prepared.index.max(), freq=frequency)
    prepared = prepared.reindex(full_index)
    if prepared[target].isna().any():
        if missing_policy == "error":
            raise _input_error(
                "Target contains missing periods or values; confirm a missing_period_policy"
                "（目标序列存在缺失期或缺失值）。",
                object_=target,
                fix=["在计划中把 missing_period_policy 设为 interpolate 或 zero 后重跑。"],
            )
        if missing_policy == "interpolate":
            prepared[target] = prepared[target].interpolate(limit_direction="both")
        elif missing_policy == "zero":
            prepared[target] = prepared[target].fillna(0)
    return prepared


def rolling_backtest(
    prepared: pd.DataFrame,
    target: str,
    methods: list[dict[str, Any]],
    backtest: dict[str, int],
    seasonal_period: int | None,
    levels: list[float],
    exogenous: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Backtest every method over rolling origins and return rows plus comparison."""
    initial = int(backtest["initial"])
    horizon = int(backtest["horizon"])
    step = int(backtest["step"])
    if initial + horizon > len(prepared):
        raise _input_error(
            "Backtest initial window and horizon exceed available history",
            object_="forecast plan backtest",
            fix=["调小 backtest.initial / backtest.horizon，或补充历史数据。"],
        )
    scale = float(np.mean(np.abs(np.diff(prepared[target].to_numpy(float)))))
    prediction_rows: list[dict[str, Any]] = []
    comparison: list[dict[str, Any]] = []

    for spec in methods:
        if spec["type"] == "judgmental":
            comparison.append(
                {
                    "id": spec["id"],
                    "type": spec["type"],
                    "status": "not_backtested",
                    "reason": "Judgmental values are final-horizon inputs, not historical origin forecasts.",
                }
            )
            continue
        actual_all: list[float] = []
        predicted_all: list[float] = []
        failures: list[str] = []
        for origin in range(initial, len(prepared) - horizon + 1, step):
            train = prepared[target].iloc[:origin]
            actual = prepared[target].iloc[origin : origin + horizon].to_numpy(float)
            exog_train = prepared[exogenous].iloc[:origin] if exogenous else None
            exog_future = prepared[exogenous].iloc[origin : origin + horizon] if exogenous else None
            try:
                fitted = fit_model(
                    train,
                    spec,
                    horizon,
                    seasonal_period,
                    levels,
                    exog_train=exog_train,
                    exog_future=exog_future,
                )
            except Exception as exc:
                failures.append(f"origin={prepared.index[origin - 1]}: {exc}")
                continue
            for offset, (actual_value, predicted_value) in enumerate(
                zip(actual, fitted.values, strict=True), start=1
            ):
                prediction_rows.append(
                    {
                        "method_id": spec["id"],
                        "method_type": spec["type"],
                        "origin": prepared.index[origin - 1].isoformat(),
                        "forecast_time": prepared.index[origin + offset - 1].isoformat(),
                        "horizon_step": offset,
                        "actual": float(actual_value),
                        "predicted": float(predicted_value),
                    }
                )
            actual_all.extend(actual.tolist())
            predicted_all.extend(fitted.values.tolist())
        if actual_all:
            computed = metrics(np.asarray(actual_all), np.asarray(predicted_all), scale)
            comparison.append(
                {
                    "id": spec["id"],
                    "type": spec["type"],
                    "status": "ok" if not failures else "partial",
                    "forecast_count": len(actual_all),
                    "failures": failures,
                    "model_settings": model_settings(spec),
                    **computed,
                }
            )
        else:
            comparison.append(
                {
                    "id": spec["id"],
                    "type": spec["type"],
                    "status": "error",
                    "forecast_count": 0,
                    "failures": failures or ["No valid rolling origins"],
                    "model_settings": model_settings(spec),
                    "mae": None,
                    "rmse": None,
                    "mape": None,
                    "mase": None,
                }
            )
    return prediction_rows, comparison


def final_forecasts(
    prepared: pd.DataFrame,
    plan: dict[str, Any],
    future_exog: pd.DataFrame | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fit every method on the full history and return forecast rows plus details."""
    target = plan["target"]
    horizon = int(plan["horizon"])
    levels = [float(level) for level in plan["intervals"]]
    seasonal_period = plan.get("seasonal_period")
    exogenous = plan.get("exogenous") or []
    if exogenous:
        missing = [column for column in exogenous if column not in prepared.columns]
        if missing:
            raise _input_error(
                f"Historical exogenous data references missing columns: {', '.join(missing)}",
                object_="forecast plan exogenous",
                fix=["核对历史数据是否包含全部外生变量列。"],
            )
        historical_exog = prepared[exogenous].apply(pd.to_numeric, errors="coerce")
        if historical_exog.isna().any().any():
            raise _input_error(
                "Historical exogenous data contains missing or nonnumeric values",
                object_="forecast plan exogenous",
                fix=["补齐外生变量的缺失或非数值后重跑。"],
            )
    else:
        historical_exog = None
    if any(method["type"] == "dynamic_regression" for method in plan["methods"]):
        if future_exog is None:
            raise _input_error(
                "Future exogenous values are required for dynamic regression",
                object_="forecast plan future_exogenous",
                fix=["在计划中给出 future_exogenous 数据文件后重跑。"],
            )
        if len(future_exog) != horizon:
            raise _input_error(
                f"Future exogenous data must contain exactly {horizon} rows",
                object_="forecast plan future_exogenous",
                fix=["把未来外生变量的行数调整为与 horizon 一致。"],
            )
        missing = [column for column in exogenous if column not in future_exog.columns]
        if missing:
            raise _input_error(
                f"Future exogenous data references missing columns: {', '.join(missing)}",
                object_="forecast plan future_exogenous",
                fix=["在未来外生变量文件中补齐计划登记的全部外生列。"],
            )
        future_exog = future_exog[exogenous].apply(pd.to_numeric, errors="coerce").reset_index(drop=True)
        if future_exog.isna().any().any():
            raise _input_error(
                "Future exogenous data contains missing or nonnumeric values",
                object_="forecast plan future_exogenous",
                fix=["补齐未来外生变量的缺失或非数值后重跑。"],
            )
    else:
        future_exog = None
    future_index = pd.date_range(prepared.index[-1], periods=horizon + 1, freq=plan["frequency"])[
        1:
    ]
    rows: list[dict[str, Any]] = []
    model_details: list[dict[str, Any]] = []
    for spec in plan["methods"]:
        try:
            fitted = fit_model(
                prepared[target],
                spec,
                horizon,
                seasonal_period,
                levels,
                exog_train=historical_exog,
                exog_future=future_exog,
            )
            intervals = fitted.native_intervals
            interval_source = "model"
            if intervals is None:
                intervals = residual_intervals(fitted.values, fitted.residuals, levels)
                interval_source = "residual_normal_approximation"
            for offset, (timestamp, value) in enumerate(
                zip(future_index, fitted.values, strict=True), start=1
            ):
                row: dict[str, Any] = {
                    "method_id": spec["id"],
                    "method_type": spec["type"],
                    "timestamp": timestamp.isoformat(),
                    "horizon_step": offset,
                    "forecast": float(value),
                    "interval_source": interval_source,
                }
                for level in levels:
                    lower, upper = intervals.get(level, (None, None)) if intervals else (None, None)
                    label = str(int(round(level * 100)))
                    row[f"lower_{label}"] = float(lower[offset - 1]) if lower is not None else None
                    row[f"upper_{label}"] = float(upper[offset - 1]) if upper is not None else None
                rows.append(row)
            model_details.append(
                {
                    "id": spec["id"],
                    "type": spec["type"],
                    "status": "ok",
                    "model_settings": model_settings(spec),
                    "details": fitted.details or {},
                }
            )
        except Exception as exc:
            model_details.append(
                {
                    "id": spec["id"],
                    "type": spec["type"],
                    "status": "error",
                    "model_settings": model_settings(spec),
                    "error": str(exc),
                }
            )
    return rows, model_details


def select_best_model(
    comparison: list[dict[str, Any]],
    model_details: list[dict[str, Any]],
    metric: str,
    policy: str,
) -> str | None:
    """Select a model; only models with a successful final fit are eligible."""
    return select_model(comparison, model_details, metric, policy)


def execution_status(
    comparison: list[dict[str, Any]], model_details: list[dict[str, Any]]
) -> str:
    """Aggregate backtest and final-fit status into succeeded/partial/failed."""
    return forecast_execution_status(comparison, model_details)


__all__ = [
    "SUCCESS_STATUSES",
    "execution_status",
    "final_forecasts",
    "metrics",
    "prepare_series",
    "rolling_backtest",
    "select_best_model",
    "validate_forecast_plan_gate",
]
