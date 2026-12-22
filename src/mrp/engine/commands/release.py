"""Finalize a reviewed release through one atomic state transition."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.domain.ids import new_run_id
from mrp.engine import gates, registry, review, transaction
from mrp.engine.commands.report import report_check_command
from mrp.engine.lock import project_lock
from mrp.engine.manifest import check_manifest_consistency, stale_release_reasons
from mrp.engine.render.manifest import layout_release_reasons, refresh_manifest
from mrp.engine.state import integrity_report, load_state, utc_now


def _acceptance_error(code: str, object_name: str, reason: str, fix: list[str], details: dict[str, Any]) -> MrpError:
    return MrpError(
        code,
        object=object_name,
        reason=reason,
        fix=fix,
        details=details,
        exit_code=ExitCode.ACCEPTANCE_FAILED,
    )


def _has_current_report(state: dict[str, Any]) -> bool:
    report_models = registry.current_artifacts(state)
    return any(item["kind"] == "report_model" for item in report_models) and any(
        item["kind"] == "report_source" for item in report_models
    )


def finalize_command(project_dir: Path, *, decision_id: str) -> dict[str, Any]:
    """Validate the release gate and move an unfinalized project to finalized.

    Every check runs before the transaction starts. The manifest is reissued
    inside the same transaction so it records the final review outcome,
    release decision and finalized status under one committed state revision.
    """

    root = Path(project_dir).resolve()
    state = load_state(root)
    with project_lock(root, "finalize"):
        release_decision = gates.require_gate_confirmed(state, "release")
        if str(release_decision.get("id")) != decision_id:
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object=decision_id,
                reason=(
                    "finalize 的决策必须是当前有效的 release 门决策："
                    + str(release_decision.get("id"))
                ),
                fix=["使用 mrp gate status --dir <project> --gate release 查看当前有效决策 id"],
                details={"active_release_decision_id": release_decision.get("id")},
            )
        if state["release"]["status"] == "finalized":
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object=str(root),
                reason="项目已经定稿，不能重复执行 finalize",
                fix=["运行 mrp validate --dir <project> 核验已定稿状态"],
            )

        problems = integrity_report(root, state)
        review_check = review.compute_release_blockers(root, state)
        blockers = list(problems)
        for reason in stale_release_reasons(state):
            blockers.append({"code": "STATE_CONFLICT", "ref": "release", "reason": reason})
        for reason in layout_release_reasons(state):
            blockers.append({"code": "LAYOUT_CHECK_FAILED", "ref": "release", "reason": reason})
        if not review_check["ok"]:
            blockers.extend(review_check["blockers"])
        if blockers:
            first = blockers[0]
            code = str(
                first.get("code")
                or ("HASH_MISMATCH" if first.get("problem") in ("missing", "tampered") else "STATE_CONFLICT")
            )
            raise _acceptance_error(
                code,
                str(first.get("ref") or first.get("path") or "release"),
                "定稿前验收未通过：" + str(first.get("reason") or first.get("problem") or first),
                [
                    "查看 details.blockers 逐项修复后重新运行 mrp validate",
                    "不得绕过评审、限制披露、布局验收或 manifest 完整性检查",
                ],
                {
                    "release_blockers": blockers,
                    "review_check": review_check,
                    "manifest_problems": check_manifest_consistency(root, state),
                },
            )

        if _has_current_report(state):
            try:
                report_check_command(root)
            except MrpError as exc:
                raise _acceptance_error(
                    exc.code,
                    exc.object,
                    "定稿前报告验收未通过：" + exc.reason,
                    list(exc.fix) or ["修正报告后重新运行 mrp report compose 与 mrp render"],
                    {"report_error": exc.to_dict()},
                ) from exc

        next_state = json.loads(json.dumps(state))
        now = utc_now()
        next_state["release"]["status"] = "finalized"
        next_state["release"]["release_decision_id"] = decision_id
        next_state["release"]["finalized_at"] = now
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = now
        manifest_content, manifest_record = refresh_manifest(
            next_state, command="finalize", run_id=new_run_id()
        )
        transaction.run_transaction(
            root,
            state,
            [
                transaction.FileOp(
                    target="deliverables/manifest.json", content=manifest_content
                )
            ],
            next_state,
            command="finalize",
            metadata={"decision_id": decision_id, "manifest_artifact_id": manifest_record["id"]},
            allow_deliverable_replace=["deliverables/manifest.json"],
        )
    return {
        "project_dir": str(root),
        "status": "finalized",
        "release": dict(next_state["release"]),
        "release_decision_id": decision_id,
        "review": review_check["latest_review"],
        "manifest_artifact": manifest_record,
        "manifest_sha256": manifest_record["sha256"],
        "revision": next_state["revision"],
        "finalized_at": now,
        "ok": True,
    }
