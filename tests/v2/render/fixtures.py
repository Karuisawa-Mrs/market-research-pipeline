"""Fixtures for the Step 9 rendering and layout tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from mrp.engine import commands
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import make_project
from tests.v2.execution.fixtures import (
    analysis_plan,
    submit_and_confirm,
    tracked_project,
    write_json,
)
from tests.v2.provenance import fixtures as provenance_fixtures

RESEARCH_DESIGN_MARKDOWN = r"""# 香料市场调研研究设计

## 研究背景

本项目研究区域香料市场的消费决策与渠道选择。

## 研究方法

采用问卷调查与描述统计，并用如下公式计算样本均值：

$$
\bar{x} = \frac{1}{n}\sum_{i=1}^{n} x_i
$$

| 阶段 | 主要产出 |
| --- | --- |
| 设计 | 研究方案与问卷 |
| 分析 | 描述统计与预测报告 |
"""


def survey_project(directory: Path) -> dict[str, Any]:
    """A full-survey project with confirmed questionnaire (incl. matrix) and sampling plans."""

    project = make_project(Path(directory) / "project", title="香料市场调研", mode="full-survey")
    provenance_fixtures.confirm_gate(project, "purpose")
    decision = provenance_fixtures.confirm_gate(project, "design")

    questionnaire = provenance_fixtures.questionnaire_plan()
    questionnaire["sections"][0]["items"].extend(
        [
            {
                "id": "Q4",
                "text": "请评价下列因素对购买决策的重要程度。",
                "response_type": "matrix",
                "required": True,
                "scale": {
                    "minimum": 1,
                    "maximum": 5,
                    "minimum_label": "很不重要",
                    "maximum_label": "非常重要",
                },
                "matrix_rows": [
                    {"id": "r1", "variable": "price_importance", "label": "价格合理性"},
                    {"id": "r2", "variable": "quality_importance", "label": "产品质量"},
                    {"id": "r3", "variable": "brand_importance", "label": "品牌声誉"},
                ],
            },
            {
                "id": "Q5",
                "variable": "monthly_spend",
                "text": "贵企业月均香料采购金额（万元）。",
                "response_type": "numeric",
                "required": False,
                "numeric": {"minimum": 0, "maximum": 10000, "integer": False, "unit": "万元"},
            },
        ]
    )
    q_path = write_json(project / "drafts" / "questionnaire-plan.json", questionnaire)
    q_submitted = commands.plan_submit_command(project, plan_type="questionnaire", plan_file=q_path)
    commands.plan_confirm_command(project, plan_id=q_submitted["plan"]["id"], decision_id=decision)

    sampling = provenance_fixtures.sampling_plan()
    sampling["strata"] = [
        {
            "variable": "企业规模",
            "allocations": [
                {"value": "小型", "proportion": 0.6},
                {"value": "中型", "proportion": 0.4},
            ],
        }
    ]
    s_path = write_json(project / "drafts" / "sampling-plan.json", sampling)
    s_submitted = commands.plan_submit_command(project, plan_type="sampling", plan_file=s_path)
    commands.plan_confirm_command(project, plan_id=s_submitted["plan"]["id"], decision_id=decision)
    return {
        "project": project,
        "questionnaire_plan_id": q_submitted["plan"]["id"],
        "sampling_plan_id": s_submitted["plan"]["id"],
    }


def report_project(directory: Path, *, simulated: bool = False) -> dict[str, Any]:
    """A tracked analysis project with a composed report source waiting to render."""

    base = Path(directory)
    frame = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [2.1, 3.9, 6.2, 8.1, 9.8, 12.1, 14.0, 16.2],
        }
    )
    project, dataset, gates = tracked_project(base, frame)
    plan = submit_and_confirm(
        project,
        plan_type="analysis",
        document=analysis_plan(dataset["path"]),
        decision_id=gates["method"],
    )
    analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
    artifact_id = analyzed["artifact"]["id"]
    limitation = commands.review_limitation_add_command(
        project, text="小样本仅用于方法验证，不代表市场总体。"
    )
    limitation_id = limitation["limitation"]["id"]
    if simulated:
        state = load_state(project)
        for item in state["artifacts"]:
            if item["kind"] == "analysis_results" and item["status"] == "succeeded":
                item["provenance"] = {
                    "track": "simulated",
                    "origin": "simulated",
                    "chain": list(item["provenance"].get("chain") or []),
                }
        state["release"]["release_class"] = "rehearsal"
        save_state(project, state)

    spec_path = write_json(
        base / "report-spec.json",
        {
            "schema_version": "2.0",
            "title": "香料市场调研分析报告",
            "profile": "academic",
            "require_sections": ["分析结论"],
            "figures": [
                {
                    "id": "fig-xy",
                    "title": "自变量与响应值散点图",
                    "caption": "展示两个核心测量变量之间的正向线性关系。",
                    "x_label": "自变量得分",
                    "y_label": "响应值",
                    "x_unit": "分",
                    "y_unit": "分",
                    "denominator": 8,
                    "source": artifact_id,
                    "figure_number": "图 1",
                }
            ],
            "allowed_numbers": [
                {"value": "2026", "source": "项目元数据", "reason": "研究年度"}
            ],
        },
    )
    narrative_path = base / "narrative.md"
    narrative_path.write_text(
        "## 分析结论\n\n"
        "本研究于 2026 年完成，样本量为 "
        f"[[v:{artifact_id}:describe.sample.n]]。\n\n"
        f"[[table:{artifact_id}:describe_descriptive]]\n\n"
        "[[figure:fig-xy]]\n\n"
        f"已知限制详见 [[limitation:{limitation_id}]]。\n",
        encoding="utf-8",
        newline="\n",
    )
    composed = commands.report_compose_command(
        project, spec_file=spec_path, narrative_file=narrative_path
    )
    return {
        "project": project,
        "artifact_id": artifact_id,
        "limitation_id": limitation_id,
        "source_id": composed["report_source"]["id"],
        "model_id": composed["report_model"]["id"],
        "spec": spec_path,
        "narrative": narrative_path,
    }
