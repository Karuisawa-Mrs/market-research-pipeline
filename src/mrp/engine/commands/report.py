"""Engine-level report compose and check commands (Step 8, design section 8.2).

``report compose`` runs in strict validate-first order: it checks the spec
schema, result bindings via ``provenance.check_result_bindings``, disk hashes,
reader-facing descriptors, tokens, placeholders, number traceability, math
symbols, disclosures and source completeness before acquiring a transaction.
Any failure writes zero files and leaves ``project.json`` untouched.

When composition succeeds, ``report_model`` and ``report_source`` are staged
and committed together in one transaction; previous active versions are
superseded with downstream invalidation propagation, and every active
limitation written into the report receives the new ``report_source`` id in
its ``disclosed_in`` list (linking Step 7's ``compute_release_blockers``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.domain.hashing import canonical_sha256, sha256_bytes, sha256_file
from mrp.domain.ids import new_run_id, next_id
from mrp.engine import invalidation, provenance, registry, transaction
from mrp.engine.lock import project_lock
from mrp.engine.outcomes import ArtifactStatus
from mrp.engine.report import compose as report_compose
from mrp.engine.report import model as report_model_builder
from mrp.engine.results import json_safe
from mrp.engine.schemas import REPORT_MODEL_SCHEMA, validate_document
from mrp.engine.state import load_state, utc_now

__all__ = [
    "report_check_command",
    "report_compose_command",
]

_ACTIVE_STATUSES = frozenset({ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value})
_HISTORY_STATUSES = frozenset({ArtifactStatus.INVALIDATED.value, ArtifactStatus.SUPERSEDED.value})


def _read_text_file(path: Path, *, label: str) -> str:
    target = Path(path)
    try:
        return target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(target),
            reason=f"{label}不存在：{target}",
            fix=[f"确认文件路径并重新提供{label}"],
        ) from exc
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(target),
            reason=f"{label}不是有效的 UTF-8 文本：{exc}",
            fix=["将文件另存为 UTF-8 编码后重试"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(target),
            reason=f"无法读取{label}：{exc}",
            fix=["检查文件权限后重试"],
        ) from exc


def _allocate_artifact_ids(state: dict[str, Any], count: int) -> list[str]:
    existing = [str(item["id"]) for item in state["artifacts"]]
    allocated: list[str] = []
    for _ in range(count):
        aid = next_id("artifact", existing)
        allocated.append(aid)
        existing.append(aid)
    return allocated


def _supersede_prior_reports(
    state: dict[str, Any],
    *,
    cause_ref: str,
) -> tuple[list[str], list[str], list[dict[str, Any]], list[str]]:
    prior_models = [
        item["id"]
        for item in state["artifacts"]
        if item["kind"] == "report_model" and item["status"] in _ACTIVE_STATUSES
    ]
    prior_sources = [
        item["id"]
        for item in state["artifacts"]
        if item["kind"] == "report_source" and item["status"] in _ACTIVE_STATUSES
    ]
    prior_ids = [*prior_models, *prior_sources]
    if not prior_ids:
        return prior_models, prior_sources, [], []

    downstream = invalidation.downstream_of(state, prior_ids)
    downstream_set = set(downstream) - set(prior_ids)
    invalidatable = [
        item["id"]
        for item in state["artifacts"]
        if item["id"] in downstream_set and item["status"] not in _HISTORY_STATUSES
    ]
    prior_set = set(prior_ids)
    for item in state["artifacts"]:
        if item["id"] in prior_set:
            item["status"] = ArtifactStatus.SUPERSEDED.value
    invalidated = (
        invalidation.invalidate_artifacts(
            state,
            invalidatable,
            cause=f"新报告源 {cause_ref} 取代旧报告产物",
            cause_ref=cause_ref,
        )
        if invalidatable
        else []
    )
    stale = invalidation.stale_reviews_for(state, [*prior_ids, *invalidatable])
    invalidation.apply_release_fallback(state)
    return prior_models, prior_sources, invalidated, stale


def report_compose_command(
    project_dir: Path,
    *,
    spec_file: Path,
    narrative_file: Path,
) -> dict[str, Any]:
    """Build ``report_model`` and compose ``report_source`` atomically."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    spec = report_model_builder.load_report_spec(Path(spec_file))
    narrative = _read_text_file(Path(narrative_file), label="narrative 文件")

    # Validate-first phase: any failure raises before locking or staging.
    model_doc, selected_artifacts = report_model_builder.build_report_model(root, state, spec)
    composed = report_compose.compose_report(model_doc, narrative, spec)

    model_bytes = (
        json.dumps(json_safe(model_doc), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    model_sha = sha256_bytes(model_bytes)
    source_bytes = composed["markdown"].encode("utf-8")
    source_sha = sha256_bytes(source_bytes)

    result_ids = [str(item["id"]) for item in selected_artifacts]
    input_refs = [
        {"ref": str(item["ref"]), "sha256": str(item["sha256"])}
        for item in (model_doc["sources"].get("inputs") or [])
    ]
    data_origin = model_doc["meta"]["data_origin"]
    track_name = "real" if data_origin == "real" else ("simulated" if data_origin == "simulated" else "none")
    provenance_record = {
        "track": track_name,
        "origin": None if data_origin == "unknown" else data_origin,
        "chain": list(model_doc["sources"].get("provenance_chain") or []),
    }
    run_id = new_run_id()

    with project_lock(root, "report compose"):
        next_state = json.loads(json.dumps(state))
        model_id, source_id = _allocate_artifact_ids(next_state, 2)
        model_rel = f"artifacts/{model_id}-report_model.json"
        source_rel = f"artifacts/{source_id}-report_source.md"

        release_before = next_state["release"]["status"]
        prior_models, prior_sources, invalidated, stale = _supersede_prior_reports(
            next_state,
            cause_ref=source_id,
        )

        model_artifact = registry.register_artifact(
            next_state,
            kind="report_model",
            relative_path=model_rel,
            sha256=model_sha,
            bytes_count=len(model_bytes),
            command="report compose",
            app_version=__version__,
            run_id=run_id,
            inputs=input_refs,
            depends_on=result_ids,
            provenance=dict(provenance_record),
            supersedes=prior_models[-1] if prior_models else None,
            status=ArtifactStatus.SUCCEEDED.value,
        )
        source_artifact = registry.register_artifact(
            next_state,
            kind="report_source",
            relative_path=source_rel,
            sha256=source_sha,
            bytes_count=len(source_bytes),
            command="report compose",
            app_version=__version__,
            run_id=run_id,
            inputs=input_refs,
            depends_on=[model_id, *result_ids],
            provenance=dict(provenance_record),
            supersedes=prior_sources[-1] if prior_sources else None,
            status=ArtifactStatus.SUCCEEDED.value,
        )
        if model_artifact["id"] != model_id or source_artifact["id"] != source_id:
            raise RuntimeError("报告产物标识分配不一致")

        disclosed_ids = set(composed["disclosed_limitations"])
        updated_limitations: list[str] = []
        for entry in next_state.get("limitations") or []:
            if entry.get("status") == "active" and entry.get("id") in disclosed_ids:
                disclosed = list(entry.get("disclosed_in") or [])
                if source_id not in disclosed:
                    disclosed.append(source_id)
                entry["disclosed_in"] = disclosed
                updated_limitations.append(str(entry["id"]))

        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        transaction.run_transaction(
            root,
            state,
            [
                transaction.FileOp(target=model_rel, content=model_bytes),
                transaction.FileOp(target=source_rel, content=source_bytes),
            ],
            next_state,
            command="report compose",
            metadata={
                "report_model_id": model_id,
                "report_source_id": source_id,
                "snapshot_sha256": model_doc["snapshot_sha256"],
            },
        )

    return {
        "project_dir": str(root),
        "report_model": model_artifact,
        "report_source": source_artifact,
        "snapshot_sha256": model_doc["snapshot_sha256"],
        "token_counts": composed["token_counts"],
        "disclosed_limitations": updated_limitations,
        "invalidated": invalidated,
        "stale_reviews": stale,
        "release_status_before": release_before,
        "release_status_after": next_state["release"]["status"],
    }


def _select_latest_artifact(state: dict[str, Any], kind: str) -> dict[str, Any]:
    matches = [
        item
        for item in state["artifacts"]
        if item["kind"] == kind and item["status"] in _ACTIVE_STATUSES
    ]
    if not matches:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=f"report:{kind}",
            reason=f"项目中没有当前有效的 {kind} 产物",
            fix=["先运行 mrp report compose --dir <project> --spec <spec.json> --narrative <narrative.md>"],
        )
    return matches[-1]


def _load_verified_file(root: Path, artifact: dict[str, Any], *, label: str) -> str:
    relative = str(artifact["path"])
    path = root / relative
    if not path.is_file():
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(artifact["id"]),
            reason=f"{label}文件缺失：{relative}",
            fix=["重新运行 mrp report compose 生成新的报告产物"],
            details={"artifact_id": artifact["id"], "path": relative, "problem": "missing"},
        )
    actual_sha = sha256_file(path)
    if actual_sha != artifact["sha256"]:
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(artifact["id"]),
            reason=f"{label}文件哈希与登记值不一致：{relative}",
            fix=["不要手工编辑受管产物；请重新运行 mrp report compose"],
            details={
                "artifact_id": artifact["id"],
                "path": relative,
                "expected_sha256": artifact["sha256"],
                "actual_sha256": actual_sha,
            },
        )
    return _read_text_file(path, label=label)


def report_check_command(
    project_dir: Path,
    *,
    report_ref: str | None = None,
    model_artifact_id: str | None = None,
) -> dict[str, Any]:
    """Read-only acceptance check for a composed report (exit 5 on content errors)."""

    root = Path(project_dir).resolve()
    state = load_state(root)

    if model_artifact_id is not None:
        model_art = registry.find_artifact(state, model_artifact_id)
        if model_art is None or model_art["kind"] != "report_model":
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=model_artifact_id,
                reason=f"未找到 report_model 产物：{model_artifact_id}",
                fix=["运行 mrp resume 查看当前有效的报告产物 id"],
            )
    else:
        model_art = _select_latest_artifact(state, "report_model")

    model_text = _load_verified_file(root, model_art, label="report_model")
    try:
        model_doc = json.loads(model_text)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(model_art["id"]),
            reason=f"report_model 不是合法 JSON：{exc}",
            fix=["重新运行 mrp report compose"],
        ) from exc
    validate_document(model_doc, REPORT_MODEL_SCHEMA)

    # Verify the model snapshot hash matches its own contents.
    body_without_hash = {k: v for k, v in model_doc.items() if k != "snapshot_sha256"}
    if canonical_sha256(body_without_hash) != model_doc["snapshot_sha256"]:
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(model_art["id"]),
            reason="report_model 的 snapshot_sha256 与内容不一致",
            fix=["重新运行 mrp report compose 生成新的报告模型"],
        )

    # Re-verify bound result artifacts against active track and status.
    bound_result_ids = [
        str(item["ref"]) for item in (model_doc["sources"].get("artifacts") or [])
    ]
    provenance.check_result_bindings(
        state,
        artifact_ids=bound_result_ids,
        release_class=state["release"].get("release_class"),
        object_name="report check",
    )

    # Load report Markdown either by artifact id, external file path, or latest report_source.
    report_artifact_id: str | None = None
    if report_ref is None:
        source_art = _select_latest_artifact(state, "report_source")
        markdown = _load_verified_file(root, source_art, label="report_source")
        report_artifact_id = str(source_art["id"])
        object_name = report_artifact_id
    elif report_ref.startswith("AR-") and registry.find_artifact(state, report_ref) is not None:
        source_art = registry.find_artifact(state, report_ref)
        assert source_art is not None
        if source_art["status"] not in _ACTIVE_STATUSES:
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object=report_ref,
                reason=f"报告产物 {report_ref} 状态为 {source_art['status']}，已不再有效",
                fix=["重新运行 mrp report compose 生成新报告"],
            )
        markdown = _load_verified_file(root, source_art, label="report_source")
        report_artifact_id = str(source_art["id"])
        object_name = report_artifact_id
    else:
        target_path = Path(report_ref)
        if not target_path.is_absolute():
            candidate = root / target_path
            target_path = candidate if candidate.exists() else target_path
        markdown = _read_text_file(target_path, label="报告 Markdown 文件")
        object_name = str(target_path)

    verification = report_compose.verify_composed_report(
        markdown,
        model_doc,
        object_name=object_name,
        exit_code=ExitCode.ACCEPTANCE_FAILED,
    )
    return {
        "project_dir": str(root),
        "report_model_id": model_art["id"],
        "report_source_id": report_artifact_id,
        "checked_object": object_name,
        "snapshot_sha256": model_doc["snapshot_sha256"],
        "ok": verification["ok"],
        "checks": verification["checks"],
    }
