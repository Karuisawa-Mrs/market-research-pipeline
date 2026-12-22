"""Fixtures for the Step 6 execution tests.

Each project is a real v2 project: a registered real dataset, a confirmed
analysis track, a confirmed purpose/design/data/method gate chain, and one
confirmed execution plan. Nothing is written straight into project.json in a
way a command would not also accept.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.engine import commands
from mrp.engine.state import load_state
from tests.v2.engine_helpers import make_project
from tests.v2.provenance.fixtures import confirm_gate


def write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + chr(10),
        encoding="utf-8",
        newline="\n",
    )
    return path


def tracked_project(
    directory: Path, frame: Any, *, filename: str = "dataset.csv"
) -> tuple[Path, dict[str, Any], dict[str, str]]:
    """Create a project with a real, tracked dataset and a valid method gate."""

    base = Path(directory)
    project = make_project(base / "project", title="执行测试项目", mode="analyze")
    source = base / filename
    frame.to_csv(source, index=False)
    inspected = commands.inspect_command(project, input_path=source, origin="real")
    gates: dict[str, str] = {}
    for gate in ("purpose", "design", "data"):
        gates[gate] = confirm_gate(project, gate)
    commands.track_set_command(
        project,
        slot="analysis",
        dataset_input_id=inspected["input"]["id"],
        decision_id=gates["data"],
    )
    gates["method"] = confirm_gate(project, "method")
    return project, inspected["input"], gates


def submit_and_confirm(
    project: Path,
    *,
    plan_type: str,
    document: dict[str, Any],
    decision_id: str,
    name: str | None = None,
) -> dict[str, Any]:
    """Write a draft, submit it as a new plan version and confirm it."""

    path = write_json(project / "drafts" / (name or plan_type + "-plan.json"), document)
    submitted = commands.plan_submit_command(project, plan_type=plan_type, plan_file=path)
    commands.plan_confirm_command(
        project,
        plan_id=submitted["plan"]["id"],
        decision_id=decision_id,
    )
    return submitted


def analysis_plan(
    input_path: str,
    methods: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """Return a confirmed-sounding analysis plan document for tests."""

    document: dict[str, Any] = {
        "schema_version": "2.0",
        "plan_version": 1,
        "status": "confirmed",
        "input": input_path,
        "methods": methods
        or [
            {
                "id": "describe",
                "type": "descriptive",
                "rationale": "描述样本的基本分布。",
                "variables": ["x", "y"],
            },
            {
                "id": "corr",
                "type": "correlation",
                "rationale": "检验两个连续变量的相关性。",
                "x": "x",
                "y": "y",
            },
        ],
        "inference_scope": "仅基于当前分析轨样本作描述性推断，不外推到未抽样总体。",
        "multiplicity_disclosure": "未做多重比较校正；本说明仅作披露，不改变 p 值。",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }
    document.update(overrides)
    return document


def forecast_plan(
    input_path: str,
    methods: list[dict[str, Any]] | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    """Return a confirmed-sounding monthly forecast plan for tests."""

    document: dict[str, Any] = {
        "schema_version": "2.0",
        "plan_version": 1,
        "status": "confirmed",
        "input": input_path,
        "time_column": "month",
        "target": "sales",
        "frequency": "MS",
        "horizon": 3,
        "seasonal_period": 12,
        "methods": methods
        or [
            {"id": "naive", "type": "naive"},
            {"id": "ses", "type": "ses"},
        ],
        "backtest": {"initial": 18, "horizon": 3, "step": 3},
        "intervals": [0.8, 0.95],
        "primary_metric": "mase",
        "selection_policy": "best_by_metric",
        "missing_period_policy": "error",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }
    document.update(overrides)
    return document


def latest_artifact(state: dict[str, Any], kind: str) -> dict[str, Any]:
    """Return the last artifact of one kind in registration order."""

    matches = [item for item in state["artifacts"] if item["kind"] == kind]
    if not matches:
        raise AssertionError("没有找到 kind=" + kind + " 的产物")
    return matches[-1]


def read_result(project: Path, state: dict[str, Any], kind: str) -> dict[str, Any]:
    artifact = latest_artifact(state, kind)
    return json.loads((project / artifact["path"]).read_text(encoding="utf-8"))


def state_of(project: Path) -> dict[str, Any]:
    return load_state(Path(project))
