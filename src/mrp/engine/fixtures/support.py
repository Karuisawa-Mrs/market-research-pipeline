"""Shared command-driving helpers for deterministic acceptance fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.engine import commands


def write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def confirm_gate(
    project: Path,
    gate: str,
    *,
    topic: str,
    decision: str,
    rationale: str,
    evidence_refs: list[dict[str, Any]] | None = None,
    supersedes: str | None = None,
) -> dict[str, Any]:
    document = write_json(
        project / "drafts" / f"decision-{gate}.json",
        {
            "topic": topic,
            "decision": decision,
            "rationale": rationale,
            "evidence_refs": list(evidence_refs or []),
            "supersedes": supersedes,
        },
    )
    return commands.gate_confirm_command(project, gate=gate, decision_file=document)


def submit_and_confirm(
    project: Path,
    *,
    plan_type: str,
    document: dict[str, Any],
    decision_id: str,
) -> dict[str, Any]:
    document["status"] = "confirmed"
    document.setdefault("confirmed_at", "2026-12-19T00:00:00Z")
    path = write_json(project / "drafts" / f"{plan_type}-plan.json", document)
    submitted = commands.plan_submit_command(project, plan_type=plan_type, plan_file=path)
    confirmed = commands.plan_confirm_command(
        project, plan_id=submitted["plan"]["id"], decision_id=decision_id
    )
    return {"submitted": submitted, "confirmed": confirmed, "plan": submitted["plan"]}


def render_and_check(project: Path, *, kind: str, input_value: str) -> dict[str, Any]:
    rendered = commands.render_command(project, kind=kind, input_value=input_value)
    deliverable = rendered["deliverable"]
    checked = commands.layout_check_command(project, deliverable=deliverable["id"])
    if not checked.get("passed"):
        raise RuntimeError(
            f"fixture 文档 {kind} 未通过逐页布局验收：{checked.get('layout_report_document')}"
        )
    return {"render": rendered, "layout": checked}


def artifact_of(state: dict[str, Any], kind: str) -> dict[str, Any]:
    matches = [item for item in state["artifacts"] if item["kind"] == kind]
    if not matches:
        raise RuntimeError(f"fixture 缺少产物：{kind}")
    return matches[-1]
