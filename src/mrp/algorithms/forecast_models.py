"""Forecast model construction, plan gates and execution status semantics.

Migrated from fix-batch1 ``scripts/mrp_core/forecast_models.py`` (S1-03, S1-04,
S1-12). The numeric behaviour is unchanged: rolling-origin backtests and the final
fit share one `model_settings` / `uses_exogenous` specification, naive stays a
mandatory baseline, prediction intervals must cover 80% and 95%, and ARIMA/SARIMA
orders are never silently defaulted.

Errors are v2 structured objects (code + object + reason + fix). The English
anchor phrases of the v1 messages are kept inside the Chinese reason so that the
migrated known-answer tests still match.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.holtwinters import ExponentialSmoothing, Holt, SimpleExpSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX

from mrp.domain.errors import ErrorCode, MrpError

SUCCESS_STATUSES = frozenset({"ok", "succeeded"})
FAILURE_STATUSES = frozenset({"error", "failed"})
#: A comparison row is partial when at least one rolling origin failed; it is
#: degraded for the overall execution status just like an outright failure.
DEGRADED_BACKTEST_STATUSES = FAILURE_STATUSES | frozenset({"partial"})


@dataclass
class ModelForecast:
    values: np.ndarray
    residuals: np.ndarray
    native_intervals: dict[float, tuple[np.ndarray, np.ndarray]] | None = None
    details: dict[str, Any] | None = None


def _method_object(spec: dict[str, Any]) -> str:
    identifier = spec.get("id") or spec.get("type") or "unknown"
    return f"forecast method {identifier}"


def _plan_error(
    reason: str,
    *,
    object_: str,
    fix: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> MrpError:
    return MrpError(
        ErrorCode.SCHEMA_INVALID,
        object=object_,
        reason=reason,
        fix=fix or [],
        details=details,
    )


def _argument_error(reason: str, *, object_: str, fix: list[str] | None = None) -> MrpError:
    return MrpError(
        ErrorCode.INVALID_ARGUMENT,
        object=object_,
        reason=reason,
        fix=fix or [],
    )


def uses_exogenous(model_type: str) -> bool:
    """Return whether a model consumes historical/future exogenous columns.

    Only dynamic regression is an explicit causal/driver model. ARIMA, SARIMA and
    the smoothing baselines are fitted as univariate models in both rolling-origin
    backtests and final forecasts so model selection and deployment share one
    construction specification.
    """
    return model_type == "dynamic_regression"


def required_order(spec: dict[str, Any], key: str, length: int) -> tuple[int, ...]:
    """Return an explicitly confirmed model order; never apply a default order."""
    value = spec.get(key)
    if not isinstance(value, list) or len(value) != length:
        raise _plan_error(
            f"预测方法 {spec.get('type')} 必须在已确认计划中显式写出 {key}"
            f"（explicit {key} required，{length} 个整数）；运行时不会静默补默认阶数。",
            object_=_method_object(spec),
            fix=[
                f"在预测计划的该方法条目中补写 \"{key}\"（{length} 个整数）后重新确认计划。",
            ],
            details={"field": key, "expected_length": length},
        )
    return tuple(value)


def validate_forecast_plan_gate(plan: dict[str, Any]) -> None:
    """Validate confirmed-plan rules that must hold before any forecast executes."""
    methods = plan.get("methods") or []
    if not any(method.get("type") == "naive" for method in methods):
        raise _plan_error(
            "预测计划必须包含 naive baseline 方法，才能把每个候选模型与最简基准比较"
            "（naive baseline missing）。",
            object_="forecast plan methods",
            fix=[
                '在预测计划的 methods 中加入 {"id": "naive", "type": "naive"} 并重新确认计划。',
            ],
        )
    intervals = [float(level) for level in plan.get("intervals") or []]
    missing_levels = [
        level
        for level in (0.8, 0.95)
        if not any(math.isclose(value, level, abs_tol=1e-9) for value in intervals)
    ]
    if missing_levels:
        levels = ", ".join(f"{level:.0%}" for level in missing_levels)
        raise _plan_error(
            "预测计划必须同时给出 80% and 95% 预测区间"
            f"（missing: {levels}）。",
            object_="forecast plan intervals",
            fix=["在预测计划的 intervals 中补齐 0.8 与 0.95 后重新确认计划。"],
            details={"missing_levels": missing_levels},
        )
    for spec in methods:
        model_type = spec.get("type")
        if model_type == "arima":
            required_order(spec, "order", 3)
        elif model_type in {"sarima", "dynamic_regression"}:
            required_order(spec, "order", 3)
            required_order(spec, "seasonal_order", 4)


def forecast_execution_status(
    comparison: list[dict[str, Any]], model_details: list[dict[str, Any]]
) -> str:
    """Aggregate backtest and final-fit status into succeeded/partial/failed."""
    if not model_details:
        return "failed"
    final_ok = [item for item in model_details if item.get("status") in SUCCESS_STATUSES]
    if not final_ok:
        return "failed"
    backtest_failed = any(item.get("status") in DEGRADED_BACKTEST_STATUSES for item in comparison)
    if len(final_ok) < len(model_details) or backtest_failed:
        return "partial"
    return "succeeded"


def select_model(
    comparison: list[dict[str, Any]],
    model_details: list[dict[str, Any]],
    metric: str,
    policy: str,
) -> str | None:
    """Select the best model, but only among models whose final fit succeeded."""
    if policy != "best_by_metric":
        return None
    final_ok_ids = {
        item.get("id") for item in model_details if item.get("status") in SUCCESS_STATUSES
    }
    valid = [
        item
        for item in comparison
        if item.get("id") in final_ok_ids
        and item.get("status") in {"ok", "succeeded", "partial"}
        and item.get(metric) is not None
    ]
    if not valid:
        return None
    return min(valid, key=lambda item: item[metric])["id"]


def model_settings(spec: dict[str, Any]) -> dict[str, Any]:
    """Return the single model construction specification shared by both stages."""
    model_type = spec["type"]
    settings: dict[str, Any] = {"type": model_type, "uses_exogenous": uses_exogenous(model_type)}
    if model_type == "arima":
        settings["order"] = list(required_order(spec, "order", 3))
        settings["trend"] = spec.get("trend")
    elif model_type in {"sarima", "dynamic_regression"}:
        settings["order"] = list(required_order(spec, "order", 3))
        settings["seasonal_order"] = list(required_order(spec, "seasonal_order", 4))
        settings["trend"] = spec.get("trend")
    elif model_type == "holt":
        settings["damped_trend"] = bool(spec.get("damped_trend", False))
    elif model_type == "holt_winters":
        settings["trend"] = spec.get("trend", "add")
        settings["seasonal"] = spec.get("seasonal", "add")
    return settings


def residual_intervals(
    forecast: np.ndarray,
    residuals: np.ndarray,
    levels: list[float],
) -> dict[float, tuple[np.ndarray, np.ndarray]]:
    """Approximate prediction intervals from the residual normal distribution."""
    clean = np.asarray(residuals, dtype=float)
    clean = clean[np.isfinite(clean)]
    sigma = float(np.std(clean, ddof=1)) if len(clean) > 1 else 0.0
    steps = np.sqrt(np.arange(1, len(forecast) + 1, dtype=float))
    result = {}
    for level in levels:
        z_value = float(stats.norm.ppf((1 + level) / 2))
        width = z_value * sigma * steps
        result[level] = (forecast - width, forecast + width)
    return result


def fit_model(
    train: Any,
    spec: dict[str, Any],
    horizon: int,
    seasonal_period: int | None,
    levels: list[float],
    exog_train: Any = None,
    exog_future: Any = None,
) -> ModelForecast:
    """Fit one model and return its forecast, residuals and native intervals."""
    model_type = spec["type"]
    values = train.to_numpy(float)
    if len(values) < 3 and model_type not in {"naive", "judgmental"}:
        raise _argument_error(
            f"预测方法 {model_type} requires at least three observations（当前 {len(values)} 条）。",
            object_=_method_object(spec),
            fix=["补充历史观测后重跑，或改用样本量要求更低的基线方法。"],
        )

    if model_type == "judgmental":
        forecast = np.asarray(spec.get("values") or [], dtype=float)
        if len(forecast) != horizon:
            raise _argument_error(
                "judgmental values must match forecast horizon"
                f"（给出 {len(forecast)} 个值，horizon={horizon}）。",
                object_=_method_object(spec),
                fix=["按预测步长补齐或删除 judgmental 计划中的 values。"],
            )
        return ModelForecast(
            forecast, np.array([], dtype=float), {}, {"basis": spec.get("basis", "")}
        )
    if model_type == "naive":
        forecast = np.repeat(values[-1], horizon)
        residuals = np.diff(values)
        return ModelForecast(forecast, residuals)
    if model_type == "seasonal_naive":
        if not seasonal_period or len(values) < seasonal_period:
            raise _argument_error(
                "seasonal_naive requires seasonal_period and at least one full cycle"
                "（缺少季节周期或历史长度不足一个周期）。",
                object_=_method_object(spec),
                fix=["在计划中写明 seasonal_period，并保证历史长度至少一个完整周期。"],
            )
        pattern = values[-seasonal_period:]
        forecast = np.resize(pattern, horizon)
        residuals = values[seasonal_period:] - values[:-seasonal_period]
        return ModelForecast(forecast, residuals)
    if model_type == "drift":
        slope = (values[-1] - values[0]) / (len(values) - 1)
        forecast = values[-1] + slope * np.arange(1, horizon + 1)
        one_step = values[:-1] + slope
        return ModelForecast(forecast, values[1:] - one_step)
    if model_type == "moving_average":
        window = int(spec.get("window", min(3, len(values))))
        if window < 1 or len(values) < window:
            raise _argument_error(
                "moving_average window exceeds available history"
                f"（window={window}，历史长度 {len(values)}）。",
                object_=_method_object(spec),
                fix=["减小窗口或在计划中给出不超过历史长度的 window。"],
            )
        forecast = np.repeat(np.mean(values[-window:]), horizon)
        fitted = pd.Series(values).rolling(window).mean().shift(1).to_numpy()
        residuals = values - fitted
        return ModelForecast(forecast, residuals)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if model_type == "ses":
            fitted = SimpleExpSmoothing(values, initialization_method="estimated").fit(
                optimized=True
            )
            forecast = np.asarray(fitted.forecast(horizon), dtype=float)
            return ModelForecast(
                forecast,
                np.asarray(fitted.resid, dtype=float),
                details={"smoothing_level": fitted.params.get("smoothing_level")},
            )
        if model_type == "holt":
            damped = bool(spec.get("damped_trend", False))
            fitted = Holt(
                values,
                damped_trend=damped,
                initialization_method="estimated",
            ).fit(optimized=True)
            forecast = np.asarray(fitted.forecast(horizon), dtype=float)
            return ModelForecast(
                forecast,
                np.asarray(fitted.resid, dtype=float),
                details={"damped_trend": damped},
            )
        if model_type == "holt_winters":
            if not seasonal_period or len(values) < seasonal_period * 2:
                raise _argument_error(
                    "holt_winters requires at least two full seasonal cycles"
                    "（历史长度不足两个完整周期）。",
                    object_=_method_object(spec),
                    fix=["补充历史观测到至少两个完整季节周期，或改用其他方法。"],
                )
            fitted = ExponentialSmoothing(
                values,
                trend=spec.get("trend", "add"),
                seasonal=spec.get("seasonal", "add"),
                seasonal_periods=seasonal_period,
                initialization_method="estimated",
            ).fit(optimized=True)
            forecast = np.asarray(fitted.forecast(horizon), dtype=float)
            return ModelForecast(forecast, np.asarray(fitted.resid, dtype=float))
        if model_type == "arima":
            order = required_order(spec, "order", 3)
            fitted = ARIMA(values, order=order, trend=spec.get("trend")).fit()
            forecast_result = fitted.get_forecast(steps=horizon)
            forecast = np.asarray(forecast_result.predicted_mean, dtype=float)
            intervals = {}
            for level in levels:
                confidence = np.asarray(forecast_result.conf_int(alpha=1 - level), dtype=float)
                intervals[level] = (confidence[:, 0], confidence[:, 1])
            return ModelForecast(
                forecast,
                np.asarray(fitted.resid, dtype=float),
                intervals,
                {"order": list(order), "aic": float(fitted.aic)},
            )
        if model_type in {"sarima", "dynamic_regression"}:
            order = required_order(spec, "order", 3)
            seasonal_order = required_order(spec, "seasonal_order", 4)
            consume_exog = uses_exogenous(model_type)
            if consume_exog and (exog_train is None or exog_future is None):
                raise _argument_error(
                    "dynamic_regression requires historical and future exogenous values"
                    "（缺少历史外生变量或未来外生变量）。",
                    object_=_method_object(spec),
                    fix=["在计划中给出 exogenous 与未来外生变量数据后重跑。"],
                )
            fitted = SARIMAX(
                values,
                exog=exog_train if consume_exog else None,
                order=order,
                seasonal_order=seasonal_order,
                trend=spec.get("trend"),
                enforce_stationarity=False,
                enforce_invertibility=False,
            ).fit(disp=False, maxiter=200)
            forecast_result = fitted.get_forecast(
                steps=horizon, exog=exog_future if consume_exog else None
            )
            forecast = np.asarray(forecast_result.predicted_mean, dtype=float)
            intervals = {}
            for level in levels:
                confidence = np.asarray(forecast_result.conf_int(alpha=1 - level), dtype=float)
                intervals[level] = (confidence[:, 0], confidence[:, 1])
            return ModelForecast(
                forecast,
                np.asarray(fitted.resid, dtype=float),
                intervals,
                {
                    "order": list(order),
                    "seasonal_order": list(seasonal_order),
                    "trend": spec.get("trend"),
                    "uses_exogenous": consume_exog,
                    "aic": float(fitted.aic),
                },
            )
    raise _argument_error(
        f"Unsupported forecast method: {model_type}",
        object_=_method_object(spec),
        fix=["改用受支持的预测方法：judgmental、naive、seasonal_naive、drift、"
             "moving_average、ses、holt、holt_winters、arima、sarima、dynamic_regression。"],
    )
