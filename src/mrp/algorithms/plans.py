"""Plan field audit and conditional plan validation (S2-05).

Every plan field is classified as "execution" (the runtime consumes it and it
changes the computation), "disclosure" (it is carried into the results and the
report but does not change any number) or "rejected" (it is not accepted at
all).

The classification is enforced, not merely documented: an unknown field, or a
field that claims execution semantics the runtime does not implement, is
rejected with a structured error instead of being silently ignored.

"multiplicity" was renamed to "multiplicity_disclosure" because the v1 plan
allowed users to declare a multiplicity procedure that the executor never
applied (S2-05). The new field is disclosure only; a non-disclosure value is
rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError

EXECUTION = "execution"
DISCLOSURE = "disclosure"
REJECTED = "rejected"


@dataclass(frozen=True)
class FieldRule:
    """One audited plan field."""

    field: str
    classification: str
    note: str


def _rules(*items: tuple[str, str, str]) -> dict[str, FieldRule]:
    return {
        field: FieldRule(field=field, classification=classification, note=note)
        for field, classification, note in items
    }


PLAN_FIELD_AUDIT: dict[str, dict[str, FieldRule]] = {
    "analysis": _rules(
        ("schema_version", EXECUTION, "计划结构版本，进入状态登记。"),
        ("plan_version", EXECUTION, "计划内容版本，进入状态登记与版本化提交。"),
        ("status", EXECUTION, "执行门：只有 confirmed 的计划可执行。"),
        ("input", EXECUTION, "绑定当前分析轨数据集，决定读入哪份数据。"),
        ("weight", EXECUTION, "weighted_estimate 的权重列，改变加权均值与近似标准误。"),
        ("methods", EXECUTION, "方法集合，决定实际执行的统计方法与参数。"),
        ("inference_scope", DISCLOSURE, "写入结果产物与报告的推断边界，不改变任何估计值。"),
        ("multiplicity", REJECTED, "v1 字段名：声明了多重性处理却没有执行语义，已改名为 multiplicity_disclosure。"),
        ("multiplicity_disclosure", DISCLOSURE, "仅披露多重性处理的说明文字，不改变 p 值或区间。"),
        ("confirmed_at", EXECUTION, "用户确认时间，进入确认记录与哈希绑定。"),
    ),
    "forecast": _rules(
        ("schema_version", EXECUTION, "计划结构版本，进入状态登记。"),
        ("plan_version", EXECUTION, "计划内容版本，进入状态登记与版本化提交。"),
        ("status", EXECUTION, "执行门：只有 confirmed 的计划可执行。"),
        ("input", EXECUTION, "绑定当前分析轨数据集。"),
        ("time_column", EXECUTION, "决定时间索引与回测原点。"),
        ("target", EXECUTION, "被预测变量，决定拟合与预测目标。"),
        ("frequency", EXECUTION, "决定重采样后的时间索引与未来期次。"),
        ("horizon", EXECUTION, "预测步数，决定拟合输出长度与区间宽度。"),
        ("seasonal_period", EXECUTION, "季节长度，决定 seasonal_naive 与 holt_winters 的构造。"),
        ("exogenous", EXECUTION, "外生变量列，决定 dynamic_regression 是否消费外生变量。"),
        ("future_exogenous", EXECUTION, "未来外生变量数据，dynamic_regression 的预测输入。"),
        ("methods", EXECUTION, "候选模型集合，决定回测与最终拟合的模型。"),
        ("backtest", EXECUTION, "滚动原点设置，决定回测样本与指标。"),
        ("intervals", EXECUTION, "预测区间水平，必须同时覆盖 80% 与 95%。"),
        ("primary_metric", EXECUTION, "选模指标，决定 best_by_metric 策略比较的指标。"),
        ("selection_policy", EXECUTION, "选模策略，决定是否选出唯一模型。"),
        ("missing_period_policy", EXECUTION, "缺失期处理，决定重索引后是否报错或填补。"),
        ("confirmed_at", EXECUTION, "用户确认时间，进入确认记录与哈希绑定。"),
    ),
    "questionnaire": _rules(
        ("schema_version", EXECUTION, "计划结构版本。"),
        ("plan_version", EXECUTION, "计划内容版本，进入状态登记与版本化提交。"),
        ("status", EXECUTION, "执行门。"),
        ("title", DISCLOSURE, "文档标题，进入渲染与报告。"),
        ("version", EXECUTION, "问卷版本，进入登记与审计。"),
        ("language", DISCLOSURE, "渲染语言标记。"),
        ("introduction", DISCLOSURE, "问卷前言文本，进入渲染文档。"),
        ("closing", DISCLOSURE, "问卷结束语文本，进入渲染文档。"),
        ("sections", EXECUTION, "题目结构与路由，决定渲染内容与模拟变量。"),
        ("scoring", EXECUTION, "计分规则（含反向题），决定派生分数。"),
        ("confirmed_at", EXECUTION, "用户确认时间。"),
    ),
    "sampling": _rules(
        ("schema_version", EXECUTION, "计划结构版本。"),
        ("plan_version", EXECUTION, "计划内容版本，进入状态登记与版本化提交。"),
        ("status", EXECUTION, "执行门。"),
        ("target_population", DISCLOSURE, "总体描述，进入抽样方案文档。"),
        ("sampling_frame", DISCLOSURE, "抽样框描述，进入抽样方案文档。"),
        ("sampling_method", DISCLOSURE, "抽样方法说明，进入抽样方案文档。"),
        ("planned_sample_size", EXECUTION, "计划样本量，决定模拟生成规模与最低可运行样本量核对。"),
        ("expected_response_rate", DISCLOSURE, "预期回答率，进入方案文档与限制说明。"),
        ("strata", EXECUTION, "分层配额，决定模拟层生成。"),
        ("inference_scope", DISCLOSURE, "推断边界，进入方案与报告。"),
        ("fieldwork", DISCLOSURE, "实施安排文本，进入方案文档。"),
        ("confirmed_at", EXECUTION, "用户确认时间。"),
    ),
    "simulation": _rules(
        ("schema_version", EXECUTION, "计划结构版本。"),
        ("plan_version", EXECUTION, "计划内容版本，进入状态登记与版本化提交。"),
        ("status", EXECUTION, "执行门。"),
        ("purpose", EXECUTION, "演练目的，决定交付类别与披露口径。"),
        ("questionnaire_spec", EXECUTION, "绑定问卷计划哈希。"),
        ("sampling_plan", EXECUTION, "绑定抽样计划哈希。"),
        ("planned_sample_size", EXECUTION, "计划样本量，决定生成规模。"),
        ("coverage_ratio", EXECUTION, "覆盖比例，决定实际生成行数。"),
        ("minimum_runnable_n", EXECUTION, "最低可运行样本量门槛。"),
        ("minimum_runnable_basis", DISCLOSURE, "门槛依据说明，进入审计与限制披露。"),
        ("key_distributions", EXECUTION, "关键分布，决定模拟取值与分布审计。"),
        ("construct_profiles", EXECUTION, "构念相关设定，决定模拟题项相关结构。"),
        ("technical_variables", EXECUTION, "技术变量，决定附加列的取值范围。"),
        ("missingness", EXECUTION, "随机缺失设定，决定缺失注入。"),
        ("text_policy", EXECUTION, "文本题策略，决定文本列生成方式。"),
        ("seed", EXECUTION, "随机种子，决定模拟可复现性。"),
        ("output", EXECUTION, "输出路径，受路径保护约束。"),
        ("separate_from_real", EXECUTION, "必须为 true，模拟轨与真实轨分离。"),
        ("confirmed_at", EXECUTION, "用户确认时间。"),
    ),
    "quality": _rules(
        ("schema_version", EXECUTION, "计划结构版本。"),
        ("plan_version", EXECUTION, "计划内容版本，进入状态登记与版本化提交。"),
        ("status", EXECUTION, "执行门。"),
        ("input", EXECUTION, "绑定待清洗数据集。"),
        ("output", EXECUTION, "衍生数据集路径，受路径保护约束。"),
        ("operations", EXECUTION, "清洗操作序列，决定缺失处理与异常值处理。"),
        ("rules", REJECTED, "Step 2 草稿字段名：v2 质量计划 Schema 使用 operations。"),
        ("report", DISCLOSURE, "质量报告说明文本，进入质量报告与限制披露。"),
        ("confirmed_at", EXECUTION, "用户确认时间。"),
    ),
}


METHOD_FIELD_AUDIT: dict[str, dict[str, FieldRule]] = {
    "analysis": _rules(
        ("id", EXECUTION, "方法标识，进入结果产物与报告。"),
        ("type", EXECUTION, "决定执行的统计方法。"),
        ("rationale", DISCLOSURE, "选择理由，写入方法门记录与报告。"),
        ("variables", EXECUTION, "参与计算的变量。"),
        ("outcome", EXECUTION, "因变量。"),
        ("predictors", EXECUTION, "自变量。"),
        ("group", EXECUTION, "分组变量。"),
        ("groups", EXECUTION, "显式指定的两组取值。"),
        ("x", EXECUTION, "第一变量。"),
        ("y", EXECUTION, "第二变量。"),
        ("method", EXECUTION, "方法内选项（相关方法等）。"),
        ("n_factors", EXECUTION, "因子个数。"),
        ("n_clusters", EXECUTION, "聚类数。"),
        ("standardize", EXECUTION, "是否标准化。"),
        ("positive_class", EXECUTION, "logistic 回归的正类。"),
        ("alpha", EXECUTION, "显著性水平，决定置信区间。"),
        ("equal_var", EXECUTION, "t 检验是否等方差。"),
        ("alternative", EXECUTION, "Mann-Whitney 备择假设。"),
        ("correction", EXECUTION, "卡方是否 Yates 校正。"),
        ("figures", EXECUTION, "是否生成图描述符。"),
    ),
    "forecast": _rules(
        ("id", EXECUTION, "模型标识，进入比较表与选模。"),
        ("type", EXECUTION, "决定拟合的预测模型。"),
        ("window", EXECUTION, "移动平均窗口。"),
        ("order", EXECUTION, "显式 ARIMA/SARIMA 非季节阶数，禁止静默补默认值。"),
        ("seasonal_order", EXECUTION, "显式 SARIMA 季节阶数，禁止静默补默认值。"),
        ("trend", EXECUTION, "趋势项设定。"),
        ("seasonal", EXECUTION, "季节项设定。"),
        ("damped_trend", EXECUTION, "Holt 阻尼趋势。"),
        ("values", EXECUTION, "judgmental 预测值。"),
        ("basis", DISCLOSURE, "judgmental 依据说明，写入模型明细与报告。"),
    ),
}


def _field_error(
    reason: str, *, object_: str, fix: list[str], details: dict[str, Any] | None = None
) -> MrpError:
    return MrpError(
        ErrorCode.SCHEMA_INVALID,
        object=object_,
        reason=reason,
        fix=fix,
        details=details,
    )


def audit_plan_fields(plan_type: str, plan: dict[str, Any]) -> dict[str, Any]:
    """Classify every top-level plan field and reject unknown ones."""
    rules = PLAN_FIELD_AUDIT.get(plan_type)
    if rules is None:
        raise _field_error(
            f"未知的计划类型：{plan_type}",
            object_=f"plan type {plan_type}",
            fix=["使用已登记的计划类型：" + ", ".join(sorted(PLAN_FIELD_AUDIT)) + "。"],
        )
    unknown = sorted(set(plan) - set(rules))
    if unknown:
        raise _field_error(
            "计划包含未登记字段，执行器不会静默忽略："
            + "、".join(unknown),
            object_=f"{plan_type} plan",
            fix=[
                "删除这些字段，或改用已登记的字段名（见 docs/design/plan-fields.md 的字段审计表）。",
            ],
            details={"unknown_fields": unknown, "plan_type": plan_type},
        )
    classification = {
        field: rules[field].classification for field in sorted(rules) if field in plan
    }
    rejected = sorted(field for field, kind in classification.items() if kind == REJECTED)
    if rejected:
        raise _field_error(
            "计划包含已拒绝字段："
            + "、".join(rejected)
            + "；这些字段声明了执行语义但当前版本不执行。",
            object_=f"{plan_type} plan",
            fix=[
                "按 docs/design/plan-fields.md 的审计表把该字段改为披露型字段名后重新提交。",
            ],
            details={
                "rejected_fields": rejected,
                "plan_type": plan_type,
                "replacements": {
                    "multiplicity": "multiplicity_disclosure",
                    "rules": "operations",
                },
            },
        )
    return {
        "plan_type": plan_type,
        "execution_fields": sorted(
            field for field, kind in classification.items() if kind == EXECUTION
        ),
        "disclosure_fields": sorted(
            field for field, kind in classification.items() if kind == DISCLOSURE
        ),
        "classification": classification,
    }


def validate_multiplicity(plan: dict[str, Any]) -> str | None:
    """Validate the renamed multiplicity field (S2-05).

    The v1 field name "multiplicity" is rejected outright: v1 accepted it while
    never applying it. "multiplicity_disclosure" is disclosure only; a
    structured value would imply an execution procedure the runtime does not
    implement, so it is rejected too.
    """
    if "multiplicity" in plan:
        raise _field_error(
            "计划字段 multiplicity 已被拒绝：它声明了多重性处理，但执行器从不据此调整结果"
            "（S2-05）。",
            object_="analysis plan multiplicity",
            fix=[
                "把 multiplicity 改名为 multiplicity_disclosure，并写成说明文字（只披露、不改变 p 值或区间）。",
            ],
            details={"rejected_field": "multiplicity", "replacement": "multiplicity_disclosure"},
        )
    value = plan.get("multiplicity_disclosure")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _field_error(
            "multiplicity_disclosure 必须是非空说明文字（只披露，不改变结果）。",
            object_="analysis plan multiplicity_disclosure",
            fix=["写一句说明多重性处理方式的文字，不要填写结构化的执行指令。"],
            details={"field": "multiplicity_disclosure"},
        )
    return value


def audit_method_fields(
    plan_type: str, method: dict[str, Any], position: int
) -> dict[str, str]:
    """Classify the fields of one planned method and reject unknown ones."""
    rules = METHOD_FIELD_AUDIT.get(plan_type, {})
    if not rules:
        return {}
    unknown = sorted(set(method) - set(rules))
    if unknown:
        identifier = method.get("id") or f"#{position}"
        raise _field_error(
            f"方法 {identifier} 包含未登记字段，执行器不会静默忽略："
            + "、".join(unknown),
            object_=f"{plan_type} method {identifier}",
            fix=[
                "删除这些字段，或改用已登记的字段名（见 docs/design/plan-fields.md）。",
            ],
            details={"unknown_fields": unknown, "method_id": identifier},
        )
    return {field: rules[field].classification for field in sorted(rules) if field in method}


def validate_analysis_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Validate the analysis plan field audit and multiplicity semantics."""
    disclosure = validate_multiplicity(plan)
    audit = audit_plan_fields("analysis", plan)
    methods = plan.get("methods") or []
    for position, method in enumerate(methods):
        if not isinstance(method, dict):
            raise _field_error(
                f"计划方法 #{position} 不是对象",
                object_="analysis plan methods",
                fix=["把每个方法条目写成对象。"],
            )
        audit_method_fields("analysis", method, position)
    audit["multiplicity_disclosure"] = disclosure
    return audit


def validate_forecast_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Validate the forecast plan field audit."""
    audit = audit_plan_fields("forecast", plan)
    methods = plan.get("methods") or []
    for position, method in enumerate(methods):
        if not isinstance(method, dict):
            raise _field_error(
                f"计划方法 #{position} 不是对象",
                object_="forecast plan methods",
                fix=["把每个方法条目写成对象。"],
            )
        audit_method_fields("forecast", method, position)
    return audit