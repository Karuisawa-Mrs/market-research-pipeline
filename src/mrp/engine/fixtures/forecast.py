"""Forecast rehearsal fixture: monthly spice-product sales with exogenous scenarios."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mrp.domain.hashing import canonical_sha256, sha256_bytes, sha256_file
from mrp.domain.ids import new_run_id
from mrp.engine import commands, registry, tracks, transaction
from mrp.engine.fixtures.support import (
    artifact_of,
    confirm_gate,
    render_and_check,
    submit_and_confirm,
    write_json,
    write_text,
)
from mrp.engine.lock import project_lock
from mrp.engine.state import load_state, utc_now

TITLE = "香料产品月度销量预测"
SEED = 20260710
RAW_INPUT = "inputs/monthly-sales.csv"
FUTURE_INPUT = "inputs/future-exogenous.csv"
SCENARIO = {
    "name": "spice-sales-monthly-rehearsal",
    "seed": SEED,
    "start": "2020-01",
    "periods": 72,
    "horizon": 6,
    "formula": "480 + 4.2*t + seasonality + 48*promotion + 35*festival + N(0,18)",
    "notice": "全部销量、促销、节庆和外生情景均为合成演练序列，不是任何企业或市场的真实观测。",
}


def _scenario_hash() -> str:
    return canonical_sha256(SCENARIO)


def synthetic_frames() -> tuple[bytes, bytes, pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(SEED)
    dates = pd.date_range("2020-01-01", periods=72, freq="MS")
    t = np.arange(len(dates))
    promotion = np.isin(t % 12, [4, 9]).astype(int)
    festival = np.isin(t % 12, [0, 1, 10, 11]).astype(int)
    seasonality = 55 * np.sin(2 * np.pi * t / 12) + 28 * np.cos(2 * np.pi * t / 12)
    sales = 480 + 4.2 * t + seasonality + 48 * promotion + 35 * festival + rng.normal(0, 18, len(t))
    marker = _scenario_hash()
    frame = pd.DataFrame(
        {
            "month": dates.strftime("%Y-%m-%d"),
            "sales": np.round(sales, 2),
            "promotion": promotion,
            "festival": festival,
            "_data_origin": "simulated",
            "_simulation_plan_sha256": marker,
        }
    )
    future_dates = pd.date_range(dates[-1] + pd.offsets.MonthBegin(1), periods=6, freq="MS")
    future_t = np.arange(len(dates), len(dates) + 6)
    future = pd.DataFrame(
        {
            "month": future_dates.strftime("%Y-%m-%d"),
            "promotion": np.isin(future_t % 12, [4, 9]).astype(int),
            "festival": np.isin(future_t % 12, [0, 1, 10, 11]).astype(int),
        }
    )
    return (
        frame.to_csv(index=False, lineterminator="\n").encode("utf-8"),
        future.to_csv(index=False, lineterminator="\n").encode("utf-8"),
        frame,
        future,
    )


def forecast_plan(frame: pd.DataFrame) -> dict[str, Any]:
    judgmental = [float(frame["sales"].iloc[-12 + index] * 1.04) for index in range(6)]
    return {
        "schema_version": "2.0",
        "status": "proposed",
        "input": RAW_INPUT,
        "time_column": "month",
        "target": "sales",
        "frequency": "MS",
        "horizon": 6,
        "seasonal_period": 12,
        "exogenous": ["promotion", "festival"],
        "future_exogenous": FUTURE_INPUT,
        "methods": [
            {
                "id": "judgment",
                "type": "judgmental",
                "values": judgmental,
                "basis": "以上年同月模拟销量叠加已确认的 4% 规划情景；仅作情景对照，不参与历史回测。",
            },
            {"id": "naive", "type": "naive"},
            {"id": "seasonal_naive", "type": "seasonal_naive"},
            {"id": "drift", "type": "drift"},
            {"id": "ses", "type": "ses"},
            {"id": "holt", "type": "holt", "damped_trend": True},
            {"id": "holt_winters", "type": "holt_winters", "trend": "add", "seasonal": "add"},
            {"id": "arima", "type": "arima", "order": [1, 1, 1]},
            {"id": "sarima", "type": "sarima", "order": [1, 1, 0], "seasonal_order": [1, 1, 0, 12]},
            {
                "id": "dynamic",
                "type": "dynamic_regression",
                "order": [1, 0, 0],
                "seasonal_order": [1, 0, 0, 12],
                "trend": "c",
            },
        ],
        "backtest": {"initial": 36, "horizon": 3, "step": 6},
        "intervals": [0.8, 0.95],
        "primary_metric": "mase",
        "selection_policy": "best_by_metric",
        "missing_period_policy": "error",
    }


def _register_rehearsal_dataset(project: Path, *, data_decision_id: str) -> dict[str, Any]:
    dataset_bytes, future_bytes, _, _ = synthetic_frames()
    dataset_sha = sha256_bytes(dataset_bytes)
    state = load_state(project)
    scenario_hash = _scenario_hash()
    with project_lock(project, "fixture"):
        next_state = json.loads(json.dumps(state))
        audit_id = registry.next_id("artifact", [item["id"] for item in next_state["artifacts"]])
        audit_path = f"artifacts/{audit_id}-fixture-simulation-audit.json"
        entry = registry.register_input(
            next_state,
            project_dir=project,
            relative_path=RAW_INPUT,
            kind="dataset",
            origin="simulated",
            row_marker_verified=True,
            simulation_audit_id=audit_id,
            sha256=dataset_sha,
            bytes_count=len(dataset_bytes),
        )
        entry["provenance"] = {
            "parent_input_id": None,
            "chain": [],
            "simulation_audit_id": audit_id,
            "simulation_plan_id": None,
            "simulation_plan_sha256": scenario_hash,
            "quality_plan_id": None,
            "quality_plan_sha256": None,
        }
        audit = {
            "schema_version": "2.0",
            "generated_at": utc_now(),
            "purpose": "pipeline_rehearsal",
            "generator": "mrp fixture --kind forecast",
            "data_origin": "simulated",
            "release_class": "rehearsal",
            "simulation_plan_id": None,
            "simulation_plan_sha256": scenario_hash,
            "scenario": SCENARIO,
            "output": RAW_INPUT,
            "output_sha256": dataset_sha,
            "future_exogenous": {
                "path": FUTURE_INPUT,
                "sha256": sha256_bytes(future_bytes),
            },
            "row_marker": {
                "column": "_data_origin",
                "value": "simulated",
                "scenario_hash_column": "_simulation_plan_sha256",
            },
            "privacy_assertions": [
                "No person names, phone numbers, email addresses or real enterprise identifiers are generated.",
                "Every historical row carries simulated origin and the fixture scenario hash.",
                "External-provided simulated datasets still require a registered audit before entering an analysis track.",
            ],
            "notice": SCENARIO["notice"],
        }
        audit_bytes = (json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        audit_sha = sha256_bytes(audit_bytes)
        audit_record = registry.register_artifact(
            next_state,
            kind="simulation_audit",
            relative_path=audit_path,
            sha256=audit_sha,
            bytes_count=len(audit_bytes),
            command="fixture",
            run_id=new_run_id(),
            inputs=[{"ref": entry["id"], "sha256": dataset_sha}],
            provenance={"track": "simulated", "origin": "simulated", "chain": [entry["id"]]},
        )
        tracks.register_track(
            next_state,
            project,
            slot="rehearsal",
            dataset_input_id=entry["id"],
            decision_id=data_decision_id,
            verify=False,
        )
        next_state["tracks"]["analysis"] = dict(next_state["tracks"]["rehearsal"])
        next_state["tracks"]["mode"] = tracks.derive_track_mode(next_state)
        release_class = tracks.derive_release_class(next_state)
        if release_class is not None:
            next_state["release"]["release_class"] = release_class
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            project,
            state,
            [
                transaction.FileOp(target=RAW_INPUT, content=dataset_bytes),
                transaction.FileOp(target=FUTURE_INPUT, content=future_bytes),
                transaction.FileOp(target=audit_path, content=audit_bytes),
            ],
            next_state,
            command="fixture",
            metadata={"kind": "forecast", "input_id": entry["id"], "audit_id": audit_record["id"]},
        )
    return {"input": entry, "audit": audit_record, "scenario_hash": scenario_hash}


def generate(project: Path) -> dict[str, Any]:
    initialized = commands.init_project(
        project, title=TITLE, mode="forecast", audience_profile="academic"
    )
    purpose = confirm_gate(
        project,
        "purpose",
        topic="预测演练任务",
        decision="演练未来六个月香料产品月度销量的多模型回测、选模与区间预测交付。",
        rationale="固定随机种子的合成序列只验证预测流程，不形成经营预测。",
    )
    design = confirm_gate(
        project,
        "design",
        topic="时间序列与情景设计",
        decision="以月度销量为目标，促销与节庆为外生变量，未来外生变量是显式规划情景。",
        rationale="时间顺序、季节周期与外部情景均在预测前登记，避免事后挑选。",
    )
    data = confirm_gate(
        project,
        "data",
        topic="模拟轨与数据边界",
        decision="以 fixture 审计的合成月度序列作为 rehearsal 分析轨，真实数据不得混入。",
        rationale="输入逐行携带模拟标记与情景哈希，登记审计后发布类别只能为 rehearsal。",
    )
    rehearsal = _register_rehearsal_dataset(project, data_decision_id=data["decision"]["id"])
    tracked = commands.track_status_command(project)
    method = confirm_gate(
        project,
        "method",
        topic="候选模型与选模口径",
        decision="比较判断、基线、平滑、ARIMA、SARIMA 与动态回归；以滚动起点 MASE 选模并要求双区间。",
        rationale="朴素基线、显式阶数、时间顺序回测和最终拟合资格均按已确认计划执行。",
    )
    _, _, frame, _ = synthetic_frames()
    plan_result = submit_and_confirm(
        project,
        plan_type="forecast",
        document=forecast_plan(frame),
        decision_id=method["decision"]["id"],
    )
    try:
        predicted = commands.forecast_command(project, plan_id=plan_result["plan"]["id"])
    except Exception as exc:
        state = load_state(project)
        artifact = artifact_of(state, "forecast_results")
        payload = json.loads((project / artifact["path"]).read_text(encoding="utf-8"))
        diagnostics = {
            "status": payload.get("execution_status"),
            "failed_models": payload.get("failed_models"),
            "failed_backtests": payload.get("failed_backtests"),
            "comparison": payload.get("comparison"),
        }
        raise RuntimeError("forecast fixture did not fully succeed: " + json.dumps(diagnostics, ensure_ascii=False)[:3500]) from exc
    artifact = predicted["artifact"]
    inference = confirm_gate(
        project,
        "inference",
        topic="预测推断边界",
        decision="预测只适用于登记情景下的模拟演练，不外推为真实销量或经营依据。",
        rationale="合成机制、外生情景和模型失败记录全部进入结果与报告，禁止因果或确定性解读。",
        evidence_refs=[{"kind": "artifact", "ref": artifact["id"], "sha256": artifact["sha256"]}],
    )
    state = load_state(project)
    spec = {
        "schema_version": "2.0",
        "title": "香料产品月度销量预测：模拟演练报告",
        "profile": "academic",
        "require_sections": ["预测任务", "回测结果", "局限与边界"],
        "allowed_numbers": [
            {"value": "2026", "source": "研究年度元数据", "reason": "标识本次模拟演练年度"}
        ],
    }
    spec_path = write_json(project / "drafts" / "report-spec.json", spec)
    comparison_id = f"{artifact['id']}:comparison"
    forecast_id = f"{artifact['id']}:forecast"
    narrative = (
        "# 预测任务\n\n"
        "本演练以合成月度序列比较多种经典预测模型，并在固定外生情景下给出条件预测。\n\n"
        "## 方法与数据\n\n"
        "历史销量、促销与节庆均为模拟值，预测区间覆盖已确认的置信水平。所有模型设定以计划登记为准，回测按时间顺序滚动起点，最终拟合与回测共享模型规格。\n\n"
        "# 回测结果\n\n"
        f"[[table:{comparison_id}]]\n\n"
        "比较表用于观察各模型相对朴素基线的误差与回测资格；只有最终拟合成功的模型才可入选。\n\n"
        "## 最终预测\n\n"
        f"[[table:{forecast_id}]]\n\n"
        "预测值与区间只是合成情景下的条件结果，区间宽度反映模型历史误差，不包含结构突变或真实市场冲击。\n\n"
        "# 局限与边界\n\n"
        "全部序列与情景均为确定性模拟，不代表任何真实香料产品销量，也不得用于库存、采购、投资或政策决策。模型排序只描述这一段人工序列的回测表现，不证明未来最优。\n"
    )
    narrative_path = write_text(project / "drafts" / "report-narrative.md", narrative)
    composed = commands.report_compose_command(project, spec_file=spec_path, narrative_file=narrative_path)
    rendered = render_and_check(project, kind="report", input_value=composed["report_source"]["id"])
    state = load_state(project)
    primary_ids = state["release"]["primary_deliverable_ids"]
    primary_artifacts = [next(item for item in state["artifacts"] if item["id"] == ref) for ref in primary_ids]
    decision_refs = [
        {"kind": "artifact", "ref": item["id"], "sha256": item["sha256"]}
        for item in primary_artifacts
    ]
    inference2 = confirm_gate(
        project,
        "inference",
        topic="完整预测交付的推断边界",
        decision="将模拟演练边界与预测不确定性写入核心报告，并据此进入评审。",
        rationale="最终预测文档已生成，所有发布内容绑定当前产物哈希。",
        evidence_refs=decision_refs,
        supersedes=inference["decision"]["id"],
    )
    findings = {
        "coverage": {
            "lenses": ["forecast", "reporting", "integrity"],
            "reviewer": "fixture-independent-reviewer",
            "method": "substantive-review-against-current-snapshot",
        },
        "issues": [],
        "completed_at": state["updated_at"],
    }
    findings_path = write_json(project / "drafts" / "review-findings.json", findings)
    reviewed = commands.review_submit_command(project, findings_file=findings_path)
    if reviewed["outcome"] != "passed":
        raise RuntimeError(f"forecast fixture review did not pass: {reviewed}")
    release = confirm_gate(
        project,
        "release",
        topic="模拟预测报告放行",
        decision="确认以 rehearsal 身份定稿模拟预测演练成果，仅用于管线验收。",
        rationale="核心报告、逐页布局、评审快照、manifest 与推断边界均在定稿时重验。",
        evidence_refs=decision_refs,
    )
    finalized = commands.finalize_command(project, decision_id=release["decision"]["id"])
    state = load_state(project)
    input_path = project / RAW_INPUT
    return {
        "kind": "forecast",
        "project_dir": str(project),
        "title": TITLE,
        "project_id": state["project_id"],
        "mode": state["mode"],
        "status": state["release"]["status"],
        "release_class": state["release"]["release_class"],
        "seed": SEED,
        "initialized": initialized,
        "tracks": {
            "track_mode": tracked["mode"],
            "release_class": tracked["release_class"],
            "dataset_input_id": tracked["analysis"]["dataset_input_id"],
            "origin": tracked["analysis"]["origin"],
            "simulation_audit_id": rehearsal["audit"]["id"],
            "scenario_hash": rehearsal["scenario_hash"],
            "input_sha256": sha256_file(input_path),
        },
        "plan_ids": {"forecast": plan_result["plan"]["id"]},
        "execution_status": predicted["execution_status"],
        "selected_model": predicted["selected_model"],
        "comparison": [
            {key: item.get(key) for key in ("id", "type", "status", "mae", "rmse", "mase")}
            for item in predicted["result"].get("comparison") or []
        ],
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
        "report": {"render": rendered["render"]["deliverable"], "layout": rendered["layout"]["layout_report"]},
        "finalized": finalized,
        "counts": {
            "decisions": len(state["decisions"]),
            "inputs": len(state["inputs"]),
            "plans": len(state["plans"]),
            "reviews": len(state["reviews"]),
            "artifacts": len(state["artifacts"]),
            "documents": len([a for a in state["artifacts"] if a["kind"].endswith("_docx")]),
            "layout_reports": len([a for a in state["artifacts"] if a["kind"] == "layout_report"]),
        },
    }
