"""The fifteen retained statistical methods, as pure computations.

Migrated from fix-batch1 ``scripts/mrp_core/analysis.py``. The numeric behaviour
is unchanged; only the packaging changes: no project paths, no file writes, no
state access. Every method returns the public result contract from
``mrp.algorithms.contracts``, so the engine can materialise tables and figures
from descriptors instead of the algorithm layer touching disk.

Methods (design section 2.3): descriptive, weighted_estimate, t_test,
paired_t_test, mann_whitney, wilcoxon, anova, kruskal, chi_square, correlation,
linear_regression, logistic_regression, reliability, factor_analysis, kmeans.
"""

from __future__ import annotations

import math
import warnings
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from sklearn.cluster import KMeans
from sklearn.decomposition import FactorAnalysis
from sklearn.metrics import roc_auc_score, silhouette_score
from sklearn.preprocessing import StandardScaler
from statsmodels.stats.diagnostic import het_breuschpagan

from mrp.algorithms.contracts import make_estimate, make_result, make_sample, make_table
from mrp.algorithms.statistics import variance_inflation_factors
from mrp.domain.errors import ErrorCode, MrpError

METHODS = (
    "descriptive",
    "weighted_estimate",
    "t_test",
    "paired_t_test",
    "mann_whitney",
    "wilcoxon",
    "anova",
    "kruskal",
    "chi_square",
    "correlation",
    "linear_regression",
    "logistic_regression",
    "reliability",
    "factor_analysis",
    "kmeans",
)


def _input_error(reason: str, *, object_: str, fix: list[str] | None = None) -> MrpError:
    return MrpError(
        ErrorCode.INVALID_ARGUMENT,
        object=object_,
        reason=reason,
        fix=fix or [],
    )


def _complete(frame: pd.DataFrame, columns: list[str], context: str) -> pd.DataFrame:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise _input_error(
            f"{context} references missing columns: {', '.join(missing)}",
            object_=context,
            fix=["核对数据集列名与计划中的变量名是否一致。"],
        )
    return frame[columns].dropna().copy()


def _numeric_complete(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    subset = _complete(frame, columns, "Analysis")
    for column in columns:
        subset[column] = pd.to_numeric(subset[column], errors="coerce")
    return subset.dropna()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "item"):
        return value.item()
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


def execute_method(
    frame: pd.DataFrame,
    spec: dict[str, Any],
    weight: str | None = None,
) -> dict[str, Any]:
    """Execute one analysis method and return a v2 result contract object."""
    method_type = spec["type"]
    if method_type == "descriptive":
        return descriptive(frame, spec)
    if method_type == "weighted_estimate":
        return weighted_estimate(frame, spec, weight)
    if method_type in {"t_test", "mann_whitney"}:
        return two_group_test(frame, spec, method_type)
    if method_type in {"paired_t_test", "wilcoxon"}:
        return paired_test(frame, spec, method_type)
    if method_type in {"anova", "kruskal"}:
        return multi_group_test(frame, spec, method_type)
    if method_type == "chi_square":
        return chi_square(frame, spec)
    if method_type == "correlation":
        return correlation(frame, spec)
    if method_type == "linear_regression":
        return linear_regression(frame, spec)
    if method_type == "logistic_regression":
        return logistic_regression(frame, spec)
    if method_type == "reliability":
        return reliability(frame, spec)
    if method_type == "factor_analysis":
        return factor_analysis(frame, spec)
    if method_type == "kmeans":
        return kmeans(frame, spec)
    raise _input_error(
        f"Unsupported analysis method: {method_type}",
        object_=f"analysis method {method_type}",
        fix=["改用受支持的分析方法：" + ", ".join(METHODS) + "。"],
    )


def descriptive(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """Summarize each planned variable and emit per-variable histogram descriptors."""
    variables = spec.get("variables") or list(frame.columns)
    _complete(frame, variables, "Descriptive analysis")
    rows: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    for variable in variables:
        series = frame[variable]
        numeric = pd.to_numeric(series, errors="coerce")
        numeric_count = int(numeric.notna().sum())
        if numeric_count >= max(3, int(series.notna().sum() * 0.8)):
            clean = numeric.dropna()
            rows.append(
                {
                    "variable": variable,
                    "kind": "numeric",
                    "n": len(clean),
                    "missing": int(series.isna().sum()),
                    "mean": float(clean.mean()),
                    "std": float(clean.std(ddof=1)) if len(clean) > 1 else None,
                    "median": float(clean.median()),
                    "min": float(clean.min()),
                    "max": float(clean.max()),
                }
            )
            if spec.get("figures", True):
                figures.append(
                    {
                        "id": f"{spec['id']}-{variable}-hist",
                        "type": "hist",
                        "title": f"{variable} 分布直方图",
                        "x": {"label": variable, "unit": "取值"},
                        "y": {"label": "频数", "unit": "个"},
                        "caption": f"图 {variable} 的分布直方图（n={len(clean)}）",
                        "denominator": len(clean),
                        "source": spec["id"],
                    }
                )
        else:
            counts = series.fillna("<missing>").value_counts(dropna=False)
            rows.append(
                {
                    "variable": variable,
                    "kind": "categorical",
                    "n": int(series.notna().sum()),
                    "missing": int(series.isna().sum()),
                    "levels": [
                        {
                            "value": _json_safe(index),
                            "count": int(value),
                            "rate": float(value / len(series)),
                        }
                        for index, value in counts.head(30).items()
                    ],
                }
            )
    table = make_table(
        f"{spec['id']}_descriptive",
        ["变量", "类型", "有效样本", "缺失", "均值", "标准差", "中位数", "最小", "最大"],
        [
            [
                row["variable"],
                row["kind"],
                row["n"],
                row["missing"],
                row.get("mean"),
                row.get("std"),
                row.get("median"),
                row.get("min"),
                row.get("max"),
            ]
            for row in rows
        ],
        source=spec["id"],
        title="描述性统计汇总",
        denominator=len(frame),
    )
    return make_result(
        spec["id"],
        "descriptive",
        sample=make_sample(len(frame)),
        diagnostics={"variables": rows},
        tables=[table],
        figures=figures,
    )


def weighted_estimate(
    frame: pd.DataFrame, spec: dict[str, Any], weight: str | None
) -> dict[str, Any]:
    """Weighted means with an approximate standard error and effective sample size."""
    if not weight:
        raise _input_error(
            "weighted_estimate requires plan-level weight column",
            object_=spec["id"],
            fix=["在已确认分析计划中写明 weight 列名后重跑。"],
        )
    variables = spec.get("variables") or []
    _complete(frame, [weight, *variables], "Weighted estimate")
    weights = pd.to_numeric(frame[weight], errors="coerce")
    if (weights.dropna() <= 0).any():
        raise _input_error(
            "Weights must be positive",
            object_=spec["id"],
            fix=["修正权重列中的非正值后重跑。"],
        )
    estimates: list[dict[str, Any]] = []
    for variable in variables:
        values = pd.to_numeric(frame[variable], errors="coerce")
        valid = values.notna() & weights.notna()
        x, w = values[valid].to_numpy(float), weights[valid].to_numpy(float)
        if not len(x):
            continue
        mean = float(np.average(x, weights=w))
        variance = float(np.sum((w**2) * ((x - mean) ** 2)) / (np.sum(w) ** 2))
        estimates.append(
            {
                "variable": variable,
                "n": len(x),
                "weighted_mean": mean,
                "approx_se": math.sqrt(max(variance, 0.0)),
                "effective_n": float(np.sum(w) ** 2 / np.sum(w**2)),
            }
        )
    return make_result(
        spec["id"],
        "weighted_estimate",
        sample=make_sample(len(frame), weighted=True),
        estimates=[
            make_estimate(
                item["variable"],
                item["weighted_mean"],
                se=item["approx_se"],
            )
            for item in estimates
        ],
        diagnostics={
            "estimates": estimates,
            "variance_note": (
                "Approximate; not a substitute for complex-design variance estimation."
            ),
        },
    )


def two_group_test(frame: pd.DataFrame, spec: dict[str, Any], kind: str) -> dict[str, Any]:
    """Two-group t test or Mann-Whitney U test."""
    outcome, group = spec["outcome"], spec["group"]
    subset = _complete(frame, [outcome, group], kind)
    subset[outcome] = pd.to_numeric(subset[outcome], errors="coerce")
    subset = subset.dropna()
    groups = spec.get("groups") or subset[group].drop_duplicates().tolist()
    if len(groups) != 2:
        raise _input_error(
            f"{kind} requires exactly two groups; found {len(groups)}",
            object_=spec["id"],
            fix=["在计划中用 groups 明确指定两个分组，或保证分组变量只含两个取值。"],
        )
    a = subset.loc[subset[group] == groups[0], outcome].to_numpy(float)
    b = subset.loc[subset[group] == groups[1], outcome].to_numpy(float)
    if min(len(a), len(b)) < 2:
        raise _input_error(
            f"{kind} requires at least two observations per group",
            object_=spec["id"],
            fix=["减少缺失值或扩大样本量后重跑。"],
        )
    diagnostics: dict[str, Any] = {
        "groups": [_json_safe(groups[0]), _json_safe(groups[1])],
        "group_n": [len(a), len(b)],
        "group_mean": [float(np.mean(a)), float(np.mean(b))],
    }
    if kind == "t_test":
        test = stats.ttest_ind(a, b, equal_var=bool(spec.get("equal_var", False)))
        pooled = math.sqrt(
            ((len(a) - 1) * np.var(a, ddof=1) + (len(b) - 1) * np.var(b, ddof=1))
            / (len(a) + len(b) - 2)
        )
        diagnostics.update(
            {
                "statistic": float(test.statistic),
                "p_value": float(test.pvalue),
                "cohen_d": float((np.mean(a) - np.mean(b)) / pooled) if pooled else None,
                "equal_var": bool(spec.get("equal_var", False)),
            }
        )
    else:
        test = stats.mannwhitneyu(a, b, alternative=spec.get("alternative", "two-sided"))
        diagnostics.update({"statistic": float(test.statistic), "p_value": float(test.pvalue)})
    return make_result(
        spec["id"],
        kind,
        sample=make_sample(len(a) + len(b)),
        estimates=[
            make_estimate(
                "group_mean_difference",
                float(np.mean(a) - np.mean(b)),
                p=diagnostics["p_value"],
            )
        ],
        diagnostics=diagnostics,
    )


def paired_test(frame: pd.DataFrame, spec: dict[str, Any], kind: str) -> dict[str, Any]:
    """Paired t test or Wilcoxon signed-rank test."""
    x, y = spec["x"], spec["y"]
    subset = _numeric_complete(frame, [x, y])
    if len(subset) < 2:
        raise _input_error(
            f"{kind} requires at least two complete pairs",
            object_=spec["id"],
            fix=["补齐成对观测后重跑。"],
        )
    if kind == "paired_t_test":
        test = stats.ttest_rel(subset[x], subset[y])
    else:
        test = stats.wilcoxon(subset[x], subset[y])
    diagnostics = {
        "x_mean": float(subset[x].mean()),
        "y_mean": float(subset[y].mean()),
        "statistic": float(test.statistic),
        "p_value": float(test.pvalue),
    }
    return make_result(
        spec["id"],
        kind,
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate("mean_difference", diagnostics["x_mean"] - diagnostics["y_mean"], p=diagnostics["p_value"])
        ],
        diagnostics=diagnostics,
    )


def multi_group_test(frame: pd.DataFrame, spec: dict[str, Any], kind: str) -> dict[str, Any]:
    """One-way ANOVA or Kruskal-Wallis test."""
    outcome, group = spec["outcome"], spec["group"]
    subset = _complete(frame, [outcome, group], kind)
    subset[outcome] = pd.to_numeric(subset[outcome], errors="coerce")
    subset = subset.dropna()
    grouped = [(name, values[outcome].to_numpy(float)) for name, values in subset.groupby(group)]
    if len(grouped) < 2 or any(len(values) < 2 for _, values in grouped):
        raise _input_error(
            f"{kind} requires at least two groups with two observations each",
            object_=spec["id"],
            fix=["补齐各组观测数后重跑。"],
        )
    arrays = [values for _, values in grouped]
    diagnostics: dict[str, Any] = {
        "groups": [
            {"value": _json_safe(name), "n": len(values), "mean": float(np.mean(values))}
            for name, values in grouped
        ]
    }
    if kind == "anova":
        test = stats.f_oneway(*arrays)
        grand = subset[outcome].mean()
        ss_between = sum(len(values) * (np.mean(values) - grand) ** 2 for values in arrays)
        ss_total = float(((subset[outcome] - grand) ** 2).sum())
        diagnostics.update(
            {
                "statistic": float(test.statistic),
                "p_value": float(test.pvalue),
                "eta_squared": float(ss_between / ss_total) if ss_total else None,
            }
        )
    else:
        test = stats.kruskal(*arrays)
        diagnostics.update({"statistic": float(test.statistic), "p_value": float(test.pvalue)})
    return make_result(
        spec["id"],
        kind,
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate("statistic", diagnostics["statistic"], p=diagnostics["p_value"])
        ],
        diagnostics=diagnostics,
    )


def chi_square(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """Chi-square test of independence between two categorical variables."""
    x, y = spec["x"], spec["y"]
    subset = _complete(frame, [x, y], "chi_square")
    table = pd.crosstab(subset[x], subset[y])
    test = stats.chi2_contingency(table, correction=bool(spec.get("correction", True)))
    chi2, p_value, dof, expected = test
    n = int(table.to_numpy().sum())
    denominator = n * max(1, min(table.shape[0] - 1, table.shape[1] - 1))
    diagnostics = {
        "statistic": float(chi2),
        "p_value": float(p_value),
        "dof": int(dof),
        "cramers_v": math.sqrt(chi2 / denominator) if denominator else None,
        "minimum_expected": float(np.min(expected)),
        "observed": {
            str(row): {str(col): int(value) for col, value in values.items()}
            for row, values in table.to_dict(orient="index").items()
        },
    }
    return make_result(
        spec["id"],
        "chi_square",
        sample=make_sample(n),
        estimates=[
            make_estimate("chi_square", diagnostics["statistic"], p=diagnostics["p_value"])
        ],
        diagnostics=diagnostics,
    )


def correlation(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """Pearson or Spearman association between two numeric variables."""
    x, y = spec["x"], spec["y"]
    subset = _numeric_complete(frame, [x, y])
    method = spec.get("method", "pearson")
    if method == "pearson":
        test = stats.pearsonr(subset[x], subset[y])
    elif method == "spearman":
        test = stats.spearmanr(subset[x], subset[y])
    else:
        raise _input_error(
            f"Unsupported correlation method: {method}",
            object_=spec["id"],
            fix=["把 method 改为 pearson 或 spearman。"],
        )
    diagnostics = {
        "method": method,
        "coefficient": float(test.statistic),
        "p_value": float(test.pvalue),
    }
    return make_result(
        spec["id"],
        "correlation",
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate("correlation", diagnostics["coefficient"], p=diagnostics["p_value"])
        ],
        diagnostics=diagnostics,
        figures=[
            {
                "id": f"{spec['id']}_scatter",
                "type": "scatter",
                "title": f"{x} 与 {y} 的关联散点图",
                "x": {"label": x, "unit": "取值"},
                "y": {"label": y, "unit": "取值"},
                "caption": f"图 {x} 与 {y} 的关联（{method}，n={len(subset)}）",
                "denominator": len(subset),
                "source": spec["id"],
            }
        ],
    )


def linear_regression(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """OLS regression with intercept-based VIF and heteroskedasticity diagnostics."""
    outcome = spec["outcome"]
    predictors = spec.get("predictors") or []
    subset = _numeric_complete(frame, [outcome, *predictors])
    if len(subset) <= len(predictors) + 2:
        raise _input_error(
            "linear_regression has too few complete observations",
            object_=spec["id"],
            fix=["补齐完整观测或减少预测变量后重跑。"],
        )
    x = sm.add_constant(subset[predictors], has_constant="add")
    model = sm.OLS(subset[outcome], x).fit()
    confidence = model.conf_int(alpha=float(spec.get("alpha", 0.05)))
    coefficients = []
    for name in model.params.index:
        coefficients.append(
            {
                "term": str(name),
                "estimate": float(model.params[name]),
                "std_error": float(model.bse[name]),
                "statistic": float(model.tvalues[name]),
                "p_value": float(model.pvalues[name]),
                "ci_low": float(confidence.loc[name, 0]),
                "ci_high": float(confidence.loc[name, 1]),
            }
        )
    vif = variance_inflation_factors(subset, predictors)
    bp = het_breuschpagan(model.resid, model.model.exog)
    table = make_table(
        f"{spec['id']}_coefficients",
        ["项", "系数", "标准误", "t 值", "p 值", "95% CI 下限", "95% CI 上限"],
        [
            [
                item["term"],
                item["estimate"],
                item["std_error"],
                item["statistic"],
                item["p_value"],
                item["ci_low"],
                item["ci_high"],
            ]
            for item in coefficients
        ],
        source=spec["id"],
        title="线性回归系数表",
        denominator=len(subset),
    )
    diagnostics = {
        "r_squared": float(model.rsquared),
        "adjusted_r_squared": float(model.rsquared_adj),
        "f_p_value": float(model.f_pvalue),
        "aic": float(model.aic),
        "bic": float(model.bic),
        "coefficients": coefficients,
        "vif": {item["term"]: item["vif"] for item in vif},
        "vif_rows": vif,
        "breusch_pagan": {"lm_statistic": float(bp[0]), "lm_p_value": float(bp[1])},
    }
    return make_result(
        spec["id"],
        "linear_regression",
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate(
                item["term"],
                item["estimate"],
                se=item["std_error"],
                ci=[item["ci_low"], item["ci_high"]],
                p=item["p_value"],
            )
            for item in coefficients
        ],
        diagnostics=diagnostics,
        tables=[table],
        figures=[
            {
                "id": f"{spec['id']}_fitted_residual",
                "type": "scatter",
                "title": "拟合值—残差诊断图",
                "x": {"label": "拟合值", "unit": "取值"},
                "y": {"label": "残差", "unit": "取值"},
                "caption": f"图 线性回归拟合值与残差（n={len(subset)}）",
                "denominator": len(subset),
                "source": spec["id"],
            }
        ],
    )


def logistic_regression(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """Binary logistic regression with odds ratios and AUC."""
    outcome = spec["outcome"]
    predictors = spec.get("predictors") or []
    subset = _complete(frame, [outcome, *predictors], "logistic_regression")
    for predictor in predictors:
        subset[predictor] = pd.to_numeric(subset[predictor], errors="coerce")
    subset = subset.dropna()
    levels = subset[outcome].drop_duplicates().tolist()
    if len(levels) != 2:
        raise _input_error(
            "logistic_regression requires a binary outcome",
            object_=spec["id"],
            fix=["确认因变量只有两个类别，或改用其他方法。"],
        )
    positive = spec.get("positive_class", levels[-1])
    y = (subset[outcome] == positive).astype(int)
    x = sm.add_constant(subset[predictors], has_constant="add")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = sm.Logit(y, x).fit(disp=False, maxiter=200)
    except Exception as exc:
        raise _input_error(
            f"Logistic regression failed: {exc}",
            object_=spec["id"],
            fix=["检查变量共线性与样本量，或改用更简单的方法。"],
        ) from exc
    confidence = model.conf_int(alpha=float(spec.get("alpha", 0.05)))
    coefficients = []
    for name in model.params.index:
        coefficients.append(
            {
                "term": str(name),
                "estimate": float(model.params[name]),
                "odds_ratio": float(np.exp(model.params[name])),
                "std_error": float(model.bse[name]),
                "p_value": float(model.pvalues[name]),
                "or_ci_low": float(np.exp(confidence.loc[name, 0])),
                "or_ci_high": float(np.exp(confidence.loc[name, 1])),
            }
        )
    probabilities = model.predict(x)
    auc = float(roc_auc_score(y, probabilities)) if y.nunique() == 2 else None
    table = make_table(
        f"{spec['id']}_coefficients",
        ["项", "系数", "优势比", "标准误", "p 值", "OR 95% CI 下限", "OR 95% CI 上限"],
        [
            [
                item["term"],
                item["estimate"],
                item["odds_ratio"],
                item["std_error"],
                item["p_value"],
                item["or_ci_low"],
                item["or_ci_high"],
            ]
            for item in coefficients
        ],
        source=spec["id"],
        title="Logistic 回归系数与优势比",
        denominator=len(subset),
    )
    diagnostics = {
        "positive_class": _json_safe(positive),
        "pseudo_r_squared": float(model.prsquared),
        "aic": float(model.aic),
        "bic": float(model.bic),
        "auc": auc,
        "converged": bool(model.mle_retvals.get("converged", False)),
        "coefficients": coefficients,
    }
    return make_result(
        spec["id"],
        "logistic_regression",
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate(
                item["term"],
                item["estimate"],
                se=item["std_error"],
                ci=[item["or_ci_low"], item["or_ci_high"]],
                p=item["p_value"],
            )
            for item in coefficients
        ],
        diagnostics=diagnostics,
        tables=[table],
    )


def cronbach_alpha(values: np.ndarray) -> float:
    """Cronbach's alpha for a complete item matrix."""
    if values.ndim != 2 or values.shape[1] < 2:
        raise _input_error(
            "Cronbach alpha requires at least two items",
            object_="cronbach_alpha",
            fix=["在计划中至少给出两个题项变量。"],
        )
    item_variance = np.var(values, axis=0, ddof=1).sum()
    total_variance = np.var(values.sum(axis=1), ddof=1)
    if total_variance <= 0:
        raise _input_error(
            "Cronbach alpha is undefined because total score variance is zero",
            object_="cronbach_alpha",
            fix=["检查题项是否存在零方差或完全一致的作答。"],
        )
    item_count = values.shape[1]
    return float(item_count / (item_count - 1) * (1 - item_variance / total_variance))


def reliability(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """Internal consistency of a scale: alpha plus alpha-if-deleted."""
    variables = spec.get("variables") or []
    subset = _numeric_complete(frame, variables)
    values = subset.to_numpy(float)
    alpha = cronbach_alpha(values)
    deleted = []
    if len(variables) > 2:
        for index, variable in enumerate(variables):
            deleted_values = np.delete(values, index, axis=1)
            deleted.append({"item": variable, "alpha_if_deleted": cronbach_alpha(deleted_values)})
    diagnostics = {"items": variables, "alpha": alpha, "alpha_if_deleted": deleted}
    return make_result(
        spec["id"],
        "reliability",
        sample=make_sample(len(subset)),
        estimates=[make_estimate("cronbach_alpha", alpha)],
        diagnostics=diagnostics,
    )


def _kmo_and_bartlett(values: np.ndarray) -> tuple[float, float, float]:
    correlation = np.corrcoef(values, rowvar=False)
    inverse = np.linalg.pinv(correlation)
    scale = np.sqrt(np.outer(np.diag(inverse), np.diag(inverse)))
    partial = -inverse / scale
    np.fill_diagonal(partial, 0)
    corr_sq = correlation**2
    partial_sq = partial**2
    np.fill_diagonal(corr_sq, 0)
    kmo = float(corr_sq.sum() / (corr_sq.sum() + partial_sq.sum()))
    n, p = values.shape
    determinant = max(float(np.linalg.det(correlation)), np.finfo(float).tiny)
    chi2 = -(n - 1 - (2 * p + 5) / 6) * math.log(determinant)
    dof = p * (p - 1) / 2
    p_value = float(stats.chi2.sf(chi2, dof))
    return kmo, float(chi2), p_value


def _varimax(
    loadings: np.ndarray, gamma: float = 1.0, iterations: int = 50, tolerance: float = 1e-6
) -> np.ndarray:
    rows, columns = loadings.shape
    rotation = np.eye(columns)
    previous = 0.0
    for _ in range(iterations):
        transformed = loadings @ rotation
        u, singular, vh = np.linalg.svd(
            loadings.T
            @ (
                transformed**3
                - (gamma / rows) * transformed @ np.diag(np.diag(transformed.T @ transformed))
            )
        )
        rotation = u @ vh
        current = singular.sum()
        if previous and current / previous < 1 + tolerance:
            break
        previous = current
    return loadings @ rotation


def factor_analysis(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """Exploratory factor analysis with varimax rotation and KMO/Bartlett checks."""
    variables = spec.get("variables") or []
    subset = _numeric_complete(frame, variables)
    if len(subset) < max(20, len(variables) * 3):
        raise _input_error(
            "factor_analysis has too few complete observations for this item set",
            object_=spec["id"],
            fix=["补齐完整观测或减少题项数量后重跑。"],
        )
    n_factors = int(spec.get("n_factors", min(3, len(variables) - 1)))
    if n_factors >= len(variables):
        raise _input_error(
            "n_factors must be smaller than the number of variables",
            object_=spec["id"],
            fix=["把 n_factors 设为小于题项数的正整数。"],
        )
    values = StandardScaler().fit_transform(subset)
    kmo, bartlett_chi2, bartlett_p = _kmo_and_bartlett(values)
    model = FactorAnalysis(n_components=n_factors, random_state=42)
    model.fit(values)
    loadings = _varimax(model.components_.T)
    columns = [f"factor_{index + 1}" for index in range(n_factors)]
    table = make_table(
        f"{spec['id']}_loadings",
        ["题项", *columns],
        [
            [variable, *[float(value) for value in loadings[index]]]
            for index, variable in enumerate(variables)
        ],
        source=spec["id"],
        title="因子载荷表（varimax 旋转）",
        denominator=len(subset),
    )
    diagnostics = {
        "variables": variables,
        "n_factors": n_factors,
        "kmo": kmo,
        "bartlett_chi2": bartlett_chi2,
        "bartlett_p_value": bartlett_p,
        "noise_variance": [float(value) for value in model.noise_variance_],
        "loadings": {
            variable: {
                columns[index]: float(loadings[row][index]) for index in range(n_factors)
            }
            for row, variable in enumerate(variables)
        },
    }
    return make_result(
        spec["id"],
        "factor_analysis",
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate("kmo", kmo, p=bartlett_p),
        ],
        diagnostics=diagnostics,
        tables=[table],
    )


def kmeans(frame: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    """k-means clustering with silhouette score and cluster centres."""
    variables = spec.get("variables") or []
    subset = _numeric_complete(frame, variables)
    n_clusters = int(spec.get("n_clusters", 3))
    if len(subset) <= n_clusters:
        raise _input_error(
            "kmeans requires more observations than clusters",
            object_=spec["id"],
            fix=["减少簇数或补充样本量后重跑。"],
        )
    scaler = StandardScaler()
    values = (
        scaler.fit_transform(subset) if spec.get("standardize", True) else subset.to_numpy(float)
    )
    model = KMeans(n_clusters=n_clusters, n_init=20, random_state=42)
    labels = model.fit_predict(values)
    score = (
        float(silhouette_score(values, labels)) if n_clusters > 1 and len(set(labels)) > 1 else None
    )
    assignments = [
        {"row_index": int(index), "cluster": int(label)}
        for index, label in zip(subset.index, labels, strict=True)
    ]
    centers = (
        scaler.inverse_transform(model.cluster_centers_)
        if spec.get("standardize", True)
        else model.cluster_centers_
    )
    center_table = make_table(
        f"{spec['id']}_centers",
        ["簇", *variables],
        [
            [int(index + 1), *[float(value) for value in row]]
            for index, row in enumerate(centers)
        ],
        source=spec["id"],
        title="聚类中心表",
        denominator=len(subset),
    )
    diagnostics = {
        "variables": variables,
        "n_clusters": n_clusters,
        "silhouette": score,
        "cluster_sizes": {
            str(int(key)): int(value)
            for key, value in pd.Series(labels).value_counts().sort_index().items()
        },
        "centers": [
            {variable: float(value) for variable, value in zip(variables, row, strict=True)}
            for row in centers
        ],
        "assignments": assignments,
    }
    return make_result(
        spec["id"],
        "kmeans",
        sample=make_sample(len(subset)),
        estimates=[
            make_estimate("silhouette", score) if score is not None else make_estimate("silhouette", 0.0)
        ],
        diagnostics=diagnostics,
        tables=[center_table],
    )
