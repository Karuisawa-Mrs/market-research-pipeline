"""Shared fixtures for the provenance tests (Step 5).

The fixtures build a small but complete project: a questionnaire plan, a
sampling plan, a simulation plan and a quality plan, all confirmed against
the data gate, so that the data commands can run end to end inside a test.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.engine import commands
from mrp.engine.state import load_state
from tests.v2.engine_helpers import make_project


def _write(path: Path, payload: dict[str, Any]) -> Path:
    """Write one JSON document and return its path."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + chr(10),
        encoding="utf-8",
        newline="\n",
    )
    return path


def questionnaire_plan() -> dict[str, Any]:
    """Return a minimal confirmed questionnaire plan."""

    return {
        "schema_version": "2.0",
        "status": "confirmed",
        "title": "测试问卷",
        "version": "1.0-test",
        "language": "zh-CN",
        "sections": [
            {
                "id": "profile",
                "title": "一、基本情况",
                "items": [
                    {
                        "id": "Q1",
                        "variable": "enterprise_size",
                        "text": "贵企业当前规模属于哪一类？",
                        "response_type": "single_choice",
                        "required": True,
                        "options": [
                            {"value": "micro", "label": "微型"},
                            {"value": "small", "label": "小型"},
                        ],
                    },
                    {
                        "id": "Q2",
                        "variable": "usage_score",
                        "text": "使用 AI 工具的频率评分。",
                        "response_type": "likert",
                        "required": True,
                        "scale": {"minimum": 1, "maximum": 5},
                    },
                    {
                        "id": "Q3",
                        "variable": "value_score",
                        "text": "AI 工具带来的价值评分。",
                        "response_type": "likert",
                        "required": True,
                        "scale": {"minimum": 1, "maximum": 5},
                    },
                ],
            }
        ],
        "scoring": [
            {
                "variable": "usage_mean",
                "method": "mean",
                "source_variables": ["usage_score", "value_score"],
                "minimum_answered": 1,
            }
        ],
        "confirmed_at": "2026-12-19T00:00:00Z",
    }


def sampling_plan() -> dict[str, Any]:
    """Return a minimal confirmed sampling plan."""

    return {
        "schema_version": "2.0",
        "status": "confirmed",
        "target_population": "测试总体",
        "sampling_frame": "测试抽样框",
        "sampling_method": "分层抽样",
        "planned_sample_size": 20,
        "expected_response_rate": 0.8,
        "inference_scope": "仅描述性结论。",
        "fieldwork": {
            "mode": "online",
            "eligibility": ["在营企业"],
            "recruitment": "公开渠道招募",
            "quality_controls": ["去重"],
            "privacy_controls": ["不生成个人信息"],
        },
        "confirmed_at": "2026-12-19T00:00:00Z",
    }


def simulation_plan() -> dict[str, Any]:
    """Return a minimal confirmed simulation plan."""

    return {
        "schema_version": "2.0",
        "status": "confirmed",
        "purpose": "pipeline_rehearsal",
        "questionnaire_spec": "plans/PL-001-questionnaire-v1.json",
        "sampling_plan": "plans/PL-002-sampling-v1.json",
        "planned_sample_size": 20,
        "coverage_ratio": 1.0,
        "minimum_runnable_n": 10,
        "minimum_runnable_basis": "描述统计至少需要 10 行。",
        "key_distributions": [
            {
                "variable": "enterprise_size",
                "probabilities": [
                    {"value": "micro", "proportion": 0.5},
                    {"value": "small", "proportion": 0.5},
                ],
            }
        ],
        "construct_profiles": [],
        "technical_variables": [],
        "missingness": [],
        "text_policy": "blank",
        "seed": 20261219,
        "output": "inputs/IN-001/simulated-responses.csv",
        "separate_from_real": True,
        "confirmed_at": "2026-12-19T00:00:00Z",
    }


def quality_plan(input_path: str, output_path: str) -> dict[str, Any]:
    """Return a minimal confirmed quality plan."""

    return {
        "schema_version": "2.0",
        "status": "confirmed",
        "input": input_path,
        "operations": [{"type": "drop_duplicates"}],
        "output": output_path,
        "confirmed_at": "2026-12-19T00:00:00Z",
    }


def confirm_gate(project: Path, gate: str) -> str:
    """Confirm one gate and return the decision id.

    The gates form a dependency chain, so the caller confirms them in the
    order purpose, design, data.
    """

    directory = project / "drafts"
    directory.mkdir(parents=True, exist_ok=True)
    path = _write(
        directory / (gate + "-decision.json"),
        {
            "topic": gate + " 门决定",
            "decision": "确认 " + gate + " 门的决定",
            "rationale": "测试用确认记录",
            "evidence_refs": [],
        },
    )
    result = commands.gate_confirm_command(
        project, gate=gate, decision_file=path
    )
    return str(result["decision"]["id"])


def confirm_data_gate(project: Path) -> str:
    """Confirm the data gate and return the decision id."""

    return confirm_gate(project, "data")


def confirm_design_gate(project: Path) -> str:
    """Confirm the design gate and return the decision id."""

    return confirm_gate(project, "design")


def submit_plans(
    project: Path,
    *,
    with_quality: bool = True,
    quality_input: str = "inputs/IN-001/simulated-responses.csv",
    quality_output: str = "inputs/IN-002/cleaned.csv",
) -> dict[str, str]:
    """Submit and confirm the four plans the data commands need."""

    confirm_gate(project, "purpose")
    confirm_gate(project, "design")
    confirm_data_gate(project)
    drafts = project / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)

    questionnaire_file = _write(drafts / "questionnaire.json", questionnaire_plan())
    questionnaire = commands.plan_submit_command(
        project, plan_type="questionnaire", plan_file=questionnaire_file
    )
    commands.plan_confirm_command(
        project,
        plan_id=questionnaire["plan"]["id"],
        decision_id=confirm_design_gate(project),
    )

    sampling_file = _write(drafts / "sampling.json", sampling_plan())
    sampling = commands.plan_submit_command(
        project, plan_type="sampling", plan_file=sampling_file
    )
    commands.plan_confirm_command(
        project,
        plan_id=sampling["plan"]["id"],
        decision_id=confirm_design_gate(project),
    )

    simulation_document = simulation_plan()
    simulation_document["questionnaire_spec"] = questionnaire["path"]
    simulation_document["sampling_plan"] = sampling["path"]
    simulation_file = _write(drafts / "simulation.json", simulation_document)
    simulation = commands.plan_submit_command(
        project, plan_type="simulation", plan_file=simulation_file
    )
    commands.plan_confirm_command(
        project,
        plan_id=simulation["plan"]["id"],
        decision_id=confirm_data_gate(project),
    )

    ids = {
        "questionnaire": questionnaire["plan"]["id"],
        "sampling": sampling["plan"]["id"],
        "simulation": simulation["plan"]["id"],
    }
    if with_quality:
        quality_file = _write(
            drafts / "quality.json", quality_plan(quality_input, quality_output)
        )
        quality = commands.plan_submit_command(
            project, plan_type="quality", plan_file=quality_file
        )
        commands.plan_confirm_command(
            project,
            plan_id=quality["plan"]["id"],
            decision_id=confirm_data_gate(project),
        )
        ids["quality"] = quality["plan"]["id"]
    return ids


def make_real_project(directory: Path, *, title: str = "溯源测试项目") -> Path:
    """Create a project with one registered real dataset."""

    project = make_project(Path(directory) / "project", title=title)
    source = Path(directory) / "real.csv"
    source.write_text("id,score\n1,3\n2,4\n", encoding="utf-8", newline="\n")
    commands.inspect_command(project, input_path=source, origin="real")
    return project


def state_of(project: Path) -> dict[str, Any]:
    """Return the current state of a project."""

    return load_state(Path(project))
