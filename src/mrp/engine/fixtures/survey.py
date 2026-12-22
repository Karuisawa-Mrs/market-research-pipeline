"""Survey rehearsal fixture: regional spice SMEs and AI tool adoption."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.engine import commands
from mrp.engine.fixtures.support import (
    artifact_of,
    confirm_gate,
    render_and_check,
    submit_and_confirm,
    write_json,
    write_text,
)
from mrp.engine.state import load_state

TITLE = "区域香料产业中小企业 AI 工具使用情况调查"
SEED = 20260710


def questionnaire_plan() -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "status": "proposed",
        "title": "区域香料产业中小企业 AI 工具使用情况调查问卷",
        "version": "2.0-fixture",
        "language": "zh-CN",
        "introduction": [
            "本问卷仅用于市场调查管线的模拟演练，尚未开展真实企业调查。",
            "模拟数据不代表任何真实企业，不得用于现实经营、市场评价或政策判断。",
        ],
        "sections": [
            {
                "id": "profile",
                "title": "一、企业基本情况",
                "items": [
                    {
                        "id": "Q1",
                        "variable": "enterprise_size",
                        "text": "贵企业当前规模属于哪一类？",
                        "response_type": "single_choice",
                        "required": True,
                        "options": [
                            {"value": "micro", "label": "微型企业"},
                            {"value": "small", "label": "小型企业"},
                            {"value": "medium", "label": "中型企业"},
                        ],
                    },
                    {
                        "id": "Q2",
                        "variable": "employee_count",
                        "text": "贵企业目前约有多少名员工？",
                        "response_type": "numeric",
                        "required": True,
                        "numeric": {"minimum": 5, "maximum": 250, "integer": True, "unit": "人"},
                    },
                    {
                        "id": "Q3",
                        "variable": "business_stage",
                        "text": "贵企业主要处于香料产业链的哪个环节？",
                        "response_type": "single_choice",
                        "required": True,
                        "options": [
                            {"value": "processing", "label": "生产加工"},
                            {"value": "trading", "label": "贸易流通"},
                            {"value": "export", "label": "出口业务"},
                        ],
                    },
                    {
                        "id": "Q4",
                        "variable": "uses_ai",
                        "text": "贵企业当前是否在经营活动中使用 AI 工具？",
                        "response_type": "single_choice",
                        "required": True,
                        "options": [
                            {"value": 0, "label": "否"},
                            {"value": 1, "label": "是"},
                        ],
                    },
                ],
            },
            {
                "id": "perceptions",
                "title": "二、对 AI 工具的评价",
                "description": "请根据实际理解选择最符合您看法的选项。",
                "page_break_before": True,
                "items": [
                    {
                        "id": "Q5",
                        "text": "以下说法在多大程度上符合您对 AI 工具价值的判断？",
                        "response_type": "matrix",
                        "required": True,
                        "scale": {
                            "minimum": 1,
                            "maximum": 5,
                            "minimum_label": "非常不同意",
                            "maximum_label": "非常同意",
                        },
                        "construct": "perceived_value",
                        "matrix_rows": [
                            {"id": "Q5a", "variable": "value_1", "label": "AI 工具有助于提高工作效率。"},
                            {"id": "Q5b", "variable": "value_2", "label": "AI 工具有助于改善经营决策。"},
                            {"id": "Q5c", "variable": "value_3", "label": "AI 工具能为企业创造实际价值。"},
                        ],
                    },
                    {
                        "id": "Q6",
                        "text": "以下说法在多大程度上符合您对 AI 工具易用性的判断？",
                        "response_type": "matrix",
                        "required": True,
                        "scale": {
                            "minimum": 1,
                            "maximum": 5,
                            "minimum_label": "非常不同意",
                            "maximum_label": "非常同意",
                        },
                        "construct": "ease_of_use",
                        "matrix_rows": [
                            {"id": "Q6a", "variable": "ease_1", "label": "学习使用 AI 工具对本企业而言较容易。"},
                            {"id": "Q6b", "variable": "ease_2", "label": "员工能够理解 AI 工具的操作方式。"},
                            {"id": "Q6c", "variable": "ease_3", "label": "AI 工具能够融入现有工作流程。"},
                        ],
                    },
                    {
                        "id": "Q7",
                        "text": "以下因素在多大程度上构成企业采用 AI 工具的障碍？",
                        "response_type": "matrix",
                        "required": True,
                        "scale": {
                            "minimum": 1,
                            "maximum": 5,
                            "minimum_label": "完全不是障碍",
                            "maximum_label": "非常严重",
                        },
                        "construct": "barrier_score",
                        "matrix_rows": [
                            {"id": "Q7a", "variable": "barrier_1", "label": "采购或订阅成本。"},
                            {"id": "Q7b", "variable": "barrier_2", "label": "缺乏相关人才与培训。"},
                            {"id": "Q7c", "variable": "barrier_3", "label": "数据安全和业务风险。"},
                        ],
                    },
                    {
                        "id": "Q8",
                        "variable": "adoption_intent",
                        "text": "未来一年内，贵企业采用或扩大使用 AI 工具的意愿如何？",
                        "response_type": "likert",
                        "required": True,
                        "scale": {
                            "minimum": 1,
                            "maximum": 5,
                            "minimum_label": "完全没有意愿",
                            "maximum_label": "意愿非常强",
                        },
                    },
                ],
            },
        ],
        "scoring": [
            {
                "variable": "perceived_value",
                "method": "mean",
                "source_variables": ["value_1", "value_2", "value_3"],
                "minimum_answered": 2,
            },
            {
                "variable": "ease_of_use",
                "method": "mean",
                "source_variables": ["ease_1", "ease_2", "ease_3"],
                "minimum_answered": 2,
            },
            {
                "variable": "barrier_score",
                "method": "mean",
                "source_variables": ["barrier_1", "barrier_2", "barrier_3"],
                "minimum_answered": 2,
            },
        ],
        "closing": ["感谢您的参与。正式调查前仍需完成认知访谈和小规模预调查。"],
    }


def sampling_plan() -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "status": "proposed",
        "target_population": "符合纳入条件的区域香料产业中小企业",
        "sampling_frame": "模拟演练使用的假设性企业名录；真实项目必须另行建立并核验抽样框",
        "sampling_method": "按企业规模分层的概率抽样设计演练",
        "planned_sample_size": 200,
        "expected_response_rate": 0.6,
        "strata": [
            {
                "variable": "enterprise_size",
                "allocations": [
                    {"value": "micro", "proportion": 0.42},
                    {"value": "small", "proportion": 0.38},
                    {"value": "medium", "proportion": 0.2},
                ],
            }
        ],
        "inference_scope": "仅用于模拟管线演练，不代表区域香料产业企业总体。",
        "fieldwork": {
            "mode": "正式项目拟采用线上问卷与定向联系结合；本夹具未实施现场调查",
            "eligibility": [
                "企业属于区域香料产业相关中小企业",
                "答题者了解企业数字工具使用情况",
            ],
            "recruitment": "正式项目依据经核验抽样框联系企业并记录接触结果",
            "quality_controls": [
                "正式发布前完成认知访谈和小规模预调查",
                "检查筛选题、跳转、完成时间、重复提交和导出变量",
            ],
            "privacy_controls": [
                "不采集与研究目的无关的个人身份信息",
                "联系方式与分析数据分离保存",
            ],
        },
    }


def simulation_plan(questionnaire_path: str, sampling_path: str) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "status": "proposed",
        "purpose": "pipeline_rehearsal",
        "questionnaire_spec": questionnaire_path,
        "sampling_plan": sampling_path,
        "planned_sample_size": 200,
        "coverage_ratio": 0.6,
        "minimum_runnable_n": 100,
        "minimum_runnable_basis": "信度、因子、回归与聚类演练至少需要 100 行模拟记录。",
        "key_distributions": [
            {
                "variable": "enterprise_size",
                "probabilities": [
                    {"value": "micro", "proportion": 0.42},
                    {"value": "small", "proportion": 0.38},
                    {"value": "medium", "proportion": 0.2},
                ],
            },
            {
                "variable": "business_stage",
                "probabilities": [
                    {"value": "processing", "proportion": 0.48},
                    {"value": "trading", "proportion": 0.34},
                    {"value": "export", "proportion": 0.18},
                ],
            },
        ],
        "construct_profiles": [
            {"name": "perceived_value", "variables": ["value_1", "value_2", "value_3"], "correlation": 0.55},
            {"name": "ease_of_use", "variables": ["ease_1", "ease_2", "ease_3"], "correlation": 0.5},
            {"name": "barrier_score", "variables": ["barrier_1", "barrier_2", "barrier_3"], "correlation": 0.5},
        ],
        "technical_variables": [
            {"variable": "sample_weight", "minimum": 0.75, "maximum": 1.35, "integer": False, "decimals": 4}
        ],
        "missingness": [],
        "text_policy": "blank",
        "seed": SEED,
        "output": "inputs/simulated-responses.csv",
        "separate_from_real": True,
    }


def analysis_plan(input_path: str) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "status": "proposed",
        "input": input_path,
        "weight": "sample_weight",
        "methods": [
            {
                "id": "desc",
                "type": "descriptive",
                "variables": ["employee_count", "perceived_value", "ease_of_use", "barrier_score", "adoption_intent", "uses_ai"],
                "rationale": "描述模拟企业的基本特征、当前使用与量表分布。",
            },
            {
                "id": "weighted",
                "type": "weighted_estimate",
                "variables": ["perceived_value", "ease_of_use", "barrier_score", "adoption_intent", "uses_ai"],
                "rationale": "演练记录权重后的估计表达，不声称设计-based 精度。",
            },
            {
                "id": "value_reliability",
                "type": "reliability",
                "variables": ["value_1", "value_2", "value_3"],
                "rationale": "检查模拟感知价值题项的内部一致性。",
            },
            {
                "id": "size_use",
                "type": "chi_square",
                "x": "enterprise_size",
                "y": "uses_ai",
                "rationale": "演练分类关联检验，不对模拟数据预设实质效应。",
            },
            {
                "id": "value_intent",
                "type": "correlation",
                "x": "perceived_value",
                "y": "adoption_intent",
                "method": "spearman",
                "rationale": "演练有序关联报告，同时保持非因果边界。",
            },
            {
                "id": "use_model",
                "type": "logistic_regression",
                "outcome": "uses_ai",
                "predictors": ["employee_count", "perceived_value", "ease_of_use", "barrier_score"],
                "positive_class": 1,
                "rationale": "演练调整关联输出，不制造实质效应。",
            },
            {
                "id": "scale_structure",
                "type": "factor_analysis",
                "variables": ["value_1", "value_2", "value_3", "ease_1", "ease_2", "ease_3", "barrier_1", "barrier_2", "barrier_3"],
                "n_factors": 3,
                "rationale": "检查显式模拟的题项结构能否支持三因子演练。",
            },
            {
                "id": "segments",
                "type": "kmeans",
                "variables": ["perceived_value", "ease_of_use", "barrier_score", "adoption_intent"],
                "n_clusters": 3,
                "standardize": True,
                "rationale": "演练描述性聚类，不把簇当作真实市场细分。",
            },
        ],
        "inference_scope": "仅用于模拟数据管线演练，结果不得外推到区域企业总体。",
        "multiplicity_disclosure": "探索性演练；报告全部已计划方法，不作确认性实质主张，亦不调整 p 值。",
    }


RESEARCH_DESIGN = r"""# 区域香料产业中小企业 AI 工具使用情况调查方案

> 本方案用于模拟数据管线演练，尚未开展真实企业调查。

## 决策问题

在不预设采用模型的前提下，识别企业当前 AI 工具使用状况、采用意愿、感知价值、易用性和障碍，为正式调查设计提供依据。

## 研究设计

正式项目拟采用描述性横断面问卷。该设计可描述样本和检验关联，不能单独建立因果关系。

## 测量与问卷

问卷包含企业特征、当前使用、价值、易用性、障碍和采用意愿。正式发布前必须完成认知访谈和预调查。

## 数据策略

本次演练按已确认的模拟计划生成带行级来源标记的记录，仅用于验证后续清洗、分析、评审和交付管线。

## 推断边界

模拟记录不代表区域香料产业企业，不得用于企业评价、市场判断或政策建议。
"""


def generate(project: Path) -> dict[str, Any]:
    initialized = commands.init_project(
        project, title=TITLE, mode="full-survey", audience_profile="academic"
    )
    purpose = confirm_gate(
        project,
        "purpose",
        topic="演练目标与边界",
        decision="仅验证调查、分析、评审与 DOCX 交付管线，不形成真实市场结论。",
        rationale="没有真实企业调查证据，所有数据必须保持 rehearsal 身份。",
    )
    design = confirm_gate(
        project,
        "design",
        topic="研究设计与测量",
        decision="采用描述性横断面问卷，覆盖企业特征、AI 使用、价值、易用性、障碍与采用意愿。",
        rationale="该设计能演练量表评分、关联分析和分层报告，但不能识别因果。",
    )
    data = confirm_gate(
        project,
        "data",
        topic="模拟数据策略",
        decision=f"按已确认模拟计划生成计划样本量六成、种子 {SEED} 的演练数据，并在清洗后保持模拟轨。",
        rationale="双比例与随机种子固定后可复现；任何结果只属于模拟演练。",
    )
    q_doc = questionnaire_plan()
    q_doc["confirmed_at"] = initialized.get("created_at", "2026-12-19T00:00:00+00:00")
    q_result = submit_and_confirm(
        project, plan_type="questionnaire", document=q_doc, decision_id=design["decision"]["id"]
    )
    s_result = submit_and_confirm(
        project, plan_type="sampling", document=sampling_plan(), decision_id=design["decision"]["id"]
    )
    sim_doc = simulation_plan(q_result["plan"]["path"], s_result["plan"]["path"])
    sim_result = submit_and_confirm(
        project, plan_type="simulation", document=sim_doc, decision_id=data["decision"]["id"]
    )
    simulated = commands.simulate_command(project, plan_id=sim_result["plan"]["id"])

    tracked = commands.track_status_command(project)

    render_and_check(
        project,
        kind="research-design",
        input_value=str(write_text(project / "drafts" / "research-design.md", RESEARCH_DESIGN)),
    )
    render_and_check(
        project, kind="questionnaire", input_value=q_result["plan"]["id"]
    )
    render_and_check(
        project, kind="sampling-fieldwork", input_value=s_result["plan"]["id"]
    )

    method = confirm_gate(
        project,
        "method",
        topic="分析方法选择",
        decision="执行已计划的描述、加权估计、信度、卡方、相关、逻辑回归、因子分析与聚类演练。",
        rationale="方法覆盖量表与分类分析，但只作管线演练与诊断，不把模拟效应当作发现。",
    )
    analysis_doc = analysis_plan(simulated["output_path"])
    analysis_result = submit_and_confirm(
        project, plan_type="analysis", document=analysis_doc, decision_id=method["decision"]["id"]
    )
    try:
        analyzed = commands.analyze_command(project, plan_id=analysis_result["plan"]["id"])
    except Exception as exc:
        state = load_state(project)
        artifact = artifact_of(state, "analysis_results")
        payload = json.loads((project / artifact["path"]).read_text(encoding="utf-8"))
        failed = [
            {"id": item.get("method_id"), "status": item.get("status"), "error": item.get("error")}
            for item in payload.get("methods", [])
            if item.get("status") != "succeeded"
        ]
        raise RuntimeError(f"survey fixture analyze failed: {failed}") from exc
    analysis_artifact = analyzed["artifact"]
    inference = confirm_gate(
        project,
        "inference",
        topic="推断边界",
        decision="结果仅作为模拟管线证据，不外推到真实企业、市场或政策。",
        rationale="输入为带审计模拟轨数据，分析只检验方法执行与报告可追溯性。",
        evidence_refs=[
            {
                "kind": "artifact",
                "ref": analysis_artifact["id"],
                "sha256": analysis_artifact["sha256"],
            }
        ],
    )

    state = load_state(project)
    result_payload = json.loads((project / analysis_artifact["path"]).read_text(encoding="utf-8"))
    table_ids: list[str] = []
    for method_result in result_payload["methods"]:
        if method_result.get("status") == "succeeded":
            for table in method_result.get("tables") or []:
                table_ids.append(f"{analysis_artifact['id']}:{table['id']}")
    if not table_ids:
        raise RuntimeError("survey fixture produced no reportable tables")
    spec = {
        "schema_version": "2.0",
        "title": "区域香料产业中小企业 AI 工具使用情况调查：模拟演练报告",
        "profile": "academic",
        "require_sections": ["研究目的", "演练结果", "局限与边界"],
        "table_descriptors": {
            "scale_structure_loadings": {
                "title": "探索性因子分析载荷矩阵（模拟演练）",
                "column_labels": {
                    "factor_1": "因子一载荷",
                    "factor_2": "因子二载荷",
                    "factor_3": "因子三载荷",
                },
                "note": "载荷来自固定随机种子的模拟题项，仅用于检查三因子演练输出，不构成构念效度证据。",
            },
            "segments_centers": {
                "title": "聚类中心特征（模拟演练）",
                "column_labels": {
                    "perceived_value": "感知价值均值",
                    "ease_of_use": "易用性均值",
                    "barrier_score": "障碍感知均值",
                    "adoption_intent": "采用意愿均值",
                },
                "note": "聚类中心只描述模拟样本的分组轮廓，不是真实市场细分。",
            },
        },
        "allowed_numbers": [
            {"value": "2026", "source": "研究年度元数据", "reason": "标识本次模拟演练年度"}
        ],
    }
    spec_path = write_json(project / "drafts" / "report-spec.json", spec)
    table_lines = "\n\n".join(f"[[table:{tid}]]" for tid in table_ids)
    narrative = (
        "# 研究目的\n\n"
        "本报告演练从模拟抽样、清洗、分析到证据链评审的完整流程，目标是检验结果、表格、来源与限制能否被确定性追踪。\n\n"
        "## 方法概览\n\n"
        "研究计划区分企业特征、AI 使用、感知价值、易用性、障碍与采用意愿。以下结果均取自运行时生成的模拟分析产物，不构成真实市场发现。\n\n"
        "# 演练结果\n\n"
        f"{table_lines}\n\n"
        "以上表格用于检查题项分布、内部一致性、关联方向和调整关联输出的可读性。数值只反映固定随机种子下的模拟关系。\n\n"
        "# 局限与边界\n\n"
        "所有企业、回答和数值均为模拟，不代表区域香料产业，也不得用于企业经营、信贷、监管或政策判断。因子与聚类只作方法演练，不能解释为真实构念结构或市场细分。\n"
    )
    narrative_path = write_text(project / "drafts" / "report-narrative.md", narrative)
    composed = commands.report_compose_command(
        project, spec_file=spec_path, narrative_file=narrative_path
    )
    report = render_and_check(
        project, kind="report", input_value=composed["report_source"]["id"]
    )

    state = load_state(project)
    primary_ids = state["release"]["primary_deliverable_ids"]
    primary_artifacts = [next(item for item in state["artifacts"] if item["id"] == ref) for ref in primary_ids]
    inference_refs = [
        {"kind": "artifact", "ref": item["id"], "sha256": item["sha256"]}
        for item in primary_artifacts
    ]
    # The inference decision was recorded before the final report existed; a new
    # superseding record binds the complete deliverable set without rewriting history.
    inference2 = confirm_gate(
        project,
        "inference",
        topic="完整交付的推断边界",
        decision="将模拟证据边界写入全部交付物，并据此进入评审。",
        rationale="完整交付物已生成，阅读者可核验所有文档均受演练身份约束。",
        evidence_refs=inference_refs,
        supersedes=inference["decision"]["id"],
    )
    review_finding = {
        "coverage": {
            "lenses": ["design", "data_analysis", "reporting", "integrity"],
            "reviewer": "fixture-independent-reviewer",
            "method": "substantive-review-against-current-snapshot",
        },
        "issues": [],
        "completed_at": state["updated_at"],
    }
    findings_path = write_json(project / "drafts" / "review-findings.json", review_finding)
    reviewed = commands.review_submit_command(project, findings_file=findings_path)
    if reviewed["outcome"] != "passed":
        raise RuntimeError(f"survey fixture review did not pass: {reviewed}")

    state = load_state(project)
    release = confirm_gate(
        project,
        "release",
        topic="模拟演练交付放行",
        decision="确认以 rehearsal 身份定稿模拟演练成果，仅用于管线验收。",
        rationale="全部核心文档、逐页验收、评审快照、限制披露和 manifest 均须在定稿时重验。",
        evidence_refs=inference_refs,
    )
    finalized = commands.finalize_command(project, decision_id=release["decision"]["id"])
    state = load_state(project)
    return {
        "kind": "survey",
        "project_dir": str(project),
        "title": TITLE,
        "project_id": state["project_id"],
        "mode": state["mode"],
        "status": state["release"]["status"],
        "release_class": state["release"]["release_class"],
        "seed": SEED,
        "initialized": initialized,
        "tracks": tracks_summary(tracked, simulated),
        "plan_ids": {
            "questionnaire": q_result["plan"]["id"],
            "sampling": s_result["plan"]["id"],
            "simulation": sim_result["plan"]["id"],
            "analysis": analysis_result["plan"]["id"],
        },
        "execution_status": analyzed["execution_status"],
        "decision_ids": {
            "purpose": purpose["decision"]["id"],
            "design": design["decision"]["id"],
            "data": data["decision"]["id"],
            "method": method["decision"]["id"],
            "inference": inference2["decision"]["id"],
            "release": release["decision"]["id"],
        },
        "review": {
            "id": reviewed["review"]["id"],
            "outcome": reviewed["outcome"],
            "snapshot_sha256": reviewed["review"]["subject"]["snapshot_sha256"],
        },
        "report": {"render": report["render"]["deliverable"], "layout": report["layout"]["layout_report"]},
        "finalized": finalized,
        "counts": fixture_counts(state),
    }


def tracks_summary(tracked: dict[str, Any], simulated: dict[str, Any]) -> dict[str, Any]:
    return {
        "track_mode": tracked["mode"],
        "release_class": tracked["release_class"],
        "dataset_input_id": tracked["analysis"]["dataset_input_id"],
        "origin": tracked["analysis"]["origin"],
        "simulation_audit_id": simulated["audit_artifact_id"],
        "row_markers": simulated["row_markers"],
    }


def fixture_counts(state: dict[str, Any]) -> dict[str, int]:
    return {
        "decisions": len(state["decisions"]),
        "inputs": len(state["inputs"]),
        "plans": len(state["plans"]),
        "reviews": len(state["reviews"]),
        "artifacts": len(state["artifacts"]),
        "documents": len([a for a in state["artifacts"] if a["kind"].endswith("_docx")]),
        "layout_reports": len([a for a in state["artifacts"] if a["kind"] == "layout_report"]),
    }
