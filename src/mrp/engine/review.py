"""Review evidence chain and risk-adjusted rounds (design section 6).

This module implements the v2 review workflow:

* ``resolve_subject`` snapshots the reviewed artifacts (defaulting to
  ``release.primary_deliverable_ids`` or explicit artifact ids) and verifies
  their registered hashes against disk.
* ``prepare_review_submission`` records ``initial`` and ``recheck`` reviews:
  a clean initial review passes in one round without forcing a second round;
  a recheck allows new finding ids and reopens the loop when a new
  ``critical`` or ``major`` issue appears; a declined blocker stays unresolved.
* ``prepare_revision`` records revision evidence, verifies before/after
  artifact hashes against registered artifacts and disk, and enforces the three
  elements of ``accepted_limitation`` (reason, active confirmed decision,
  active limitation entry).
* ``compute_release_blockers`` recomputes review validity, open blockers and
  limitation disclosure from the current state and files on disk instead of
  trusting historical outcome summaries.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_bytes, sha256_file, subject_snapshot_sha256
from mrp.domain.ids import next_id
from mrp.engine import invalidation, transaction
from mrp.engine.outcomes import ArtifactStatus, ReleaseStatus, is_current_artifact
from mrp.engine.registry import find_artifact, find_decision
from mrp.engine.schemas import REVIEW_SCHEMA, REVISION_SCHEMA, validate_document
from mrp.engine.state import utc_now

BLOCKING_SEVERITIES: tuple[str, ...] = ("critical", "major")
ALL_SEVERITIES: tuple[str, ...] = ("critical", "major", "minor", "note")
VALID_LENSES: tuple[str, ...] = (
    "design",
    "data_analysis",
    "forecast",
    "reporting",
    "integrity",
)
RESOLVED_DISPOSITIONS: tuple[str, ...] = ("completed", "accepted_limitation")


def read_json_document(path: Path, *, label: str) -> dict[str, Any]:
    """Read a JSON object from disk and translate IO/parse errors cleanly."""

    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(target),
            reason=label + "不存在：" + str(target),
            fix=["确认文件路径，或先生成该 JSON 文件后重试"],
        ) from exc
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(target),
            reason=label + "不是有效的 UTF-8 文本：" + str(exc),
            fix=["用 UTF-8 编码另存该 JSON 文件后重试", "不要提交二进制或其他编码的文件"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(target),
            reason="无法读取" + label + "：" + str(exc),
            fix=["检查文件权限后重试"],
        ) from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(target),
            reason=label + "不是合法 JSON：" + str(exc),
            fix=["修正 JSON 语法后重试"],
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    if not isinstance(document, dict):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=str(target),
            reason=label + "必须是 JSON 对象",
            fix=["把" + label + "写成一个 JSON 对象"],
        )
    return document


def _serialize_json(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _parse_subject_spec(subject: str | Sequence[str]) -> list[str]:
    if isinstance(subject, str):
        parts = [item.strip() for item in subject.split(",") if item.strip()]
    else:
        parts = []
        for item in subject:
            for part in str(item).split(","):
                stripped = part.strip()
                if stripped:
                    parts.append(stripped)
    if not parts:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--subject",
            reason="被审对象不能为空",
            fix=["传入 primary，或一个或多个 AR-xxx 产物 id（逗号分隔）"],
        )
    return parts


def resolve_subject(
    project_dir: Path,
    state: dict[str, Any],
    subject: str | Sequence[str] = "primary",
) -> dict[str, Any]:
    """Snapshot the target reviewed artifacts and verify their disk hashes."""

    root = Path(project_dir).resolve()
    parts = _parse_subject_spec(subject)
    if parts == ["primary"]:
        artifact_ids = list(state["release"]["primary_deliverable_ids"])
        if not artifact_ids:
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object="release.primary_deliverable_ids",
                reason="项目尚未登记主交付物，无法以 primary 作为评审主体",
                fix=[
                    "先完成交付物渲染与登记；或",
                    "使用 --subject AR-xxx 显式指定要审查的当前有效产物",
                ],
                next_command="mrp resume --dir " + str(root),
            )
    elif "primary" in parts:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--subject",
            reason="primary 不能与具体产物 id 混合指定",
            fix=["单独使用 --subject primary，或仅列出 AR-xxx 产物 id"],
        )
    else:
        artifact_ids = list(dict.fromkeys(parts))

    entries: list[dict[str, str]] = []
    for artifact_id in artifact_ids:
        artifact = find_artifact(state, artifact_id)
        if artifact is None:
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=artifact_id,
                reason="被审产物不存在：" + artifact_id,
                fix=["运行 mrp resume --dir <project> 查看当前登记的产物 id"],
            )
        if not is_current_artifact(artifact["status"]):
            raise MrpError(
                ErrorCode.REVIEW_SUBJECT_STALE,
                object=artifact_id,
                reason="被审产物状态为 "
                + str(artifact["status"])
                + "，不属于当前有效产物集合",
                fix=["改用最新有效产物 id 作为评审主体"],
                details={"artifact_id": artifact_id, "status": artifact["status"]},
            )
        disk_path = root / artifact["path"]
        if not disk_path.is_file():
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=artifact["path"],
                reason="被审产物文件缺失：" + artifact["path"],
                fix=["恢复缺失文件或重新生成该产物后再提交评审"],
                details={"artifact_id": artifact_id},
            )
        actual_sha = sha256_file(disk_path)
        if actual_sha != artifact["sha256"]:
            raise MrpError(
                ErrorCode.HASH_MISMATCH,
                object=artifact_id,
                reason="被审产物磁盘哈希与登记哈希不一致：" + artifact_id,
                fix=["不要手工修改受管产物；重新生成产物后再提交评审"],
                details={
                    "artifact_id": artifact_id,
                    "path": artifact["path"],
                    "expected_sha256": artifact["sha256"],
                    "actual_sha256": actual_sha,
                },
            )
        entries.append({"ref": artifact_id, "sha256": artifact["sha256"]})

    normalized = sorted(entries, key=lambda item: (item["ref"], item["sha256"]))
    return {
        "artifacts": normalized,
        "snapshot_sha256": subject_snapshot_sha256(normalized),
    }


def _verify_supplied_subject(
    supplied: Any,
    resolved: dict[str, Any],
    *,
    source: str,
) -> None:
    if not isinstance(supplied, dict):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=source,
            reason="findings 中的 subject 必须是 JSON 对象",
            fix=["省略 subject 由执行器自动抓拍，或提供完整的 artifacts 与 snapshot_sha256"],
        )
    artifacts = supplied.get("artifacts")
    snapshot = supplied.get("snapshot_sha256")
    if not isinstance(artifacts, list) or not isinstance(snapshot, str):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=source,
            reason="findings 中的 subject 缺少 artifacts 或 snapshot_sha256",
            fix=["省略 subject 由执行器自动抓拍，或补齐 artifacts 与 snapshot_sha256"],
        )
    try:
        normalized_supplied = sorted(
            (
                {"ref": str(item["ref"]), "sha256": str(item["sha256"])}
                for item in artifacts
            ),
            key=lambda item: (item["ref"], item["sha256"]),
        )
    except (KeyError, TypeError) as exc:
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=source,
            reason="findings.subject.artifacts 每项必须包含 ref 与 sha256",
            fix=["检查 subject.artifacts 字段结构"],
        ) from exc
    if (
        normalized_supplied != resolved["artifacts"]
        or snapshot != resolved["snapshot_sha256"]
    ):
        raise MrpError(
            ErrorCode.REVIEW_SUBJECT_STALE,
            object=source,
            reason="findings 自带的 subject 快照与当前被审产物哈希不一致",
            fix=[
                "基于当前有效产物重新评审并更新快照；或",
                "省略 subject 字段由执行器在提交时抓拍当前快照",
            ],
            details={
                "expected_snapshot_sha256": resolved["snapshot_sha256"],
                "actual_snapshot_sha256": snapshot,
                "expected_artifacts": resolved["artifacts"],
                "actual_artifacts": normalized_supplied,
            },
        )


def find_review(state: dict[str, Any], review_id: str) -> dict[str, Any] | None:
    """Return one review record by id."""

    for item in state["reviews"]:
        if item["id"] == review_id:
            return item
    return None


def latest_active_review(state: dict[str, Any]) -> dict[str, Any] | None:
    """Return the latest non-superseded review record, if any."""

    active = [item for item in state["reviews"] if item["status"] != "superseded"]
    if not active:
        return None
    return max(active, key=lambda item: (int(item["sequence"]), item["id"]))


def find_limitation(state: dict[str, Any], limitation_id: str) -> dict[str, Any] | None:
    """Return one limitation entry by id."""

    for item in state["limitations"]:
        if item["id"] == limitation_id:
            return item
    return None


def register_limitation(
    state: dict[str, Any],
    *,
    text: str,
    decision_id: str | None = None,
    source_issue_id: str | None = None,
    disclosed_in: Iterable[str] = (),
) -> dict[str, Any]:
    """Append a limitation entry to state.limitations and return it."""

    clean_text = str(text).strip()
    if not clean_text:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="limitation.text",
            reason="限制项说明文本不能为空",
            fix=["提供具体的限制内容说明"],
        )
    if decision_id is not None:
        _require_confirmed_active_decision(state, decision_id, context="限制项登记")
    disclosed = [str(item).strip() for item in disclosed_in if str(item).strip()]
    limitation_id = next_id("limitation", [item["id"] for item in state["limitations"]])
    record = {
        "id": limitation_id,
        "text": clean_text,
        "source_issue_id": source_issue_id,
        "decision_id": decision_id,
        "status": "active",
        "disclosed_in": disclosed,
        "created_at": utc_now(),
    }
    state["limitations"].append(record)
    return record


def _require_confirmed_active_decision(
    state: dict[str, Any],
    decision_id: str,
    *,
    context: str,
) -> dict[str, Any]:
    decision = find_decision(state, decision_id)
    if decision is None:
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=decision_id,
            reason=context + "引用的用户决策不存在：" + str(decision_id),
            fix=["先运行 mrp gate confirm 登记并确认一条用户决策记录"],
        )
    if decision.get("status") != "active":
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=decision_id,
            reason=context
            + "引用的用户决策状态为 "
            + str(decision.get("status"))
            + "，必须为 active",
            fix=["改用当前 active 且已确认的用户决策记录"],
        )
    confirmed_at = (decision.get("confirmation") or {}).get("confirmed_at")
    if not isinstance(confirmed_at, str) or not confirmed_at.strip():
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=decision_id,
            reason=context + "引用的用户决策缺少确认时间",
            fix=["重新确认该用户决策并记录 confirmation.confirmed_at"],
        )
    return decision


def validate_accepted_limitation(
    state: dict[str, Any],
    item: dict[str, Any],
) -> dict[str, Any]:
    """Enforce the three mandatory elements of accepted_limitation (section 6.3)."""

    issue_id = str(item.get("issue_id", "<unknown>"))
    reason = item.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=issue_id,
            reason="accepted_limitation 缺少理由（reason）",
            fix=["补齐接受该限制而不修复的具体理由"],
        )
    decision_id = item.get("user_decision_id")
    if not isinstance(decision_id, str) or not decision_id.strip():
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=issue_id,
            reason="accepted_limitation 缺少用户决策引用（user_decision_id）",
            fix=["提供指向 active 且已确认决策记录的 user_decision_id"],
        )
    decision = _require_confirmed_active_decision(
        state, decision_id, context="accepted_limitation(" + issue_id + ")"
    )
    limitation_id = item.get("limitation_id")
    if not isinstance(limitation_id, str) or not limitation_id.strip():
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=issue_id,
            reason="accepted_limitation 缺少限制项引用（limitation_id）",
            fix=["先登记 active 限制项并填写 limitation_id"],
        )
    limitation = find_limitation(state, limitation_id)
    if limitation is None:
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=limitation_id,
            reason="accepted_limitation 引用的限制项不存在：" + limitation_id,
            fix=["先通过 mrp review limitation-add 登记该限制项"],
        )
    if limitation.get("status") != "active":
        raise MrpError(
            ErrorCode.LIMITATION_UNDISCLOSED,
            object=limitation_id,
            reason="accepted_limitation 引用的限制项不是 active 状态："
            + str(limitation.get("status")),
            fix=["使用 active 状态的限制项，或重新登记新的限制项"],
        )
    return {"decision": decision, "limitation": limitation, "reason": reason.strip()}


def _supersedes_chain_hashes(state: dict[str, Any], artifact: dict[str, Any]) -> set[str]:
    hashes = {artifact["sha256"]}
    seen = {artifact["id"]}
    cursor = artifact.get("supersedes")
    while cursor and cursor not in seen:
        seen.add(cursor)
        prev = find_artifact(state, cursor)
        if prev is None:
            break
        hashes.add(prev["sha256"])
        cursor = prev.get("supersedes")
    return hashes


def validate_changed_artifacts(
    project_dir: Path,
    state: dict[str, Any],
    changed_artifacts: Sequence[dict[str, Any]],
    *,
    issue_id: str,
) -> list[dict[str, str]]:
    """Verify every before/after artifact hash recorded in a revision item."""

    root = Path(project_dir).resolve()
    known_hashes = {item["sha256"] for item in state["artifacts"]}
    verified: list[dict[str, str]] = []
    for entry in changed_artifacts:
        ref = entry["ref"]
        before_sha = entry["before_sha256"]
        after_sha = entry["after_sha256"]
        artifact = find_artifact(state, ref)
        if artifact is None:
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=ref,
                reason="修订记录 " + issue_id + " 引用的改后产物不存在：" + ref,
                fix=["填写状态中已登记的产物 id"],
            )
        if artifact["sha256"] != after_sha:
            raise MrpError(
                ErrorCode.HASH_MISMATCH,
                object=ref,
                reason="修订记录 " + issue_id + " 的 after_sha256 与登记哈希不一致：" + ref,
                fix=["按当前产物实际 SHA-256 更新 changed_artifacts.after_sha256"],
                details={
                    "issue_id": issue_id,
                    "ref": ref,
                    "expected_sha256": artifact["sha256"],
                    "actual_sha256": after_sha,
                },
            )
        disk_path = root / artifact["path"]
        if not disk_path.is_file():
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=artifact["path"],
                reason="修订记录 " + issue_id + " 引用的改后产物文件缺失：" + artifact["path"],
                fix=["确认产物文件存在于项目中后再提交修订"],
            )
        actual_disk_sha = sha256_file(disk_path)
        if actual_disk_sha != after_sha:
            raise MrpError(
                ErrorCode.HASH_MISMATCH,
                object=ref,
                reason="修订记录 " + issue_id + " 引用的改后产物磁盘哈希与登记不一致",
                fix=["重新生成产物并更新修订证据"],
                details={
                    "issue_id": issue_id,
                    "ref": ref,
                    "expected_sha256": after_sha,
                    "actual_sha256": actual_disk_sha,
                },
            )
        chain_hashes = _supersedes_chain_hashes(state, artifact)
        if before_sha not in chain_hashes and before_sha not in known_hashes:
            raise MrpError(
                ErrorCode.HASH_MISMATCH,
                object=ref,
                reason="修订记录 " + issue_id + " 的 before_sha256 未在任何已登记产物历史中找到",
                fix=["填写改前版本的实际 SHA-256（来自 supersedes 前驱或历史产物登记）"],
                details={
                    "issue_id": issue_id,
                    "ref": ref,
                    "before_sha256": before_sha,
                },
            )
        verified.append(
            {
                "ref": ref,
                "before_sha256": before_sha,
                "after_sha256": after_sha,
            }
        )
    return verified


def load_review_findings(project_dir: Path, review_record: dict[str, Any]) -> dict[str, Any]:
    """Load and validate the persisted findings document of one review."""

    findings_ref = review_record.get("findings_ref")
    if not findings_ref:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=review_record["id"],
            reason="评审记录缺少 findings_ref：" + review_record["id"],
            fix=["重新提交该评审并登记 findings 文件"],
        )
    document = read_json_document(
        Path(project_dir).resolve() / findings_ref,
        label="评审 findings 文件(" + review_record["id"] + ")",
    )
    validate_document(document, REVIEW_SCHEMA)
    return document


def load_revision_documents(
    project_dir: Path,
    state: dict[str, Any],
    *,
    review_id: str | None = None,
) -> list[dict[str, Any]]:
    """Load and hash-verify persisted revision documents."""

    root = Path(project_dir).resolve()
    documents: list[dict[str, Any]] = []
    for entry in state["revisions"]:
        if review_id is not None and entry["review_id"] != review_id:
            continue
        path = root / entry["path"]
        if not path.is_file():
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=entry["path"],
                reason="修订记录文件缺失：" + entry["path"],
                fix=["恢复修订记录文件或检查项目完整性"],
            )
        actual = sha256_file(path)
        if actual != entry["sha256"]:
            raise MrpError(
                ErrorCode.HASH_MISMATCH,
                object=entry["path"],
                reason="修订记录文件哈希与登记不一致：" + entry["path"],
                fix=["不要手工篡改已登记的修订记录"],
                details={
                    "expected_sha256": entry["sha256"],
                    "actual_sha256": actual,
                },
            )
        doc = read_json_document(path, label="修订记录文件(" + entry["review_id"] + ")")
        validate_document(doc, REVISION_SCHEMA)
        documents.append(doc)
    return documents


def _latest_dispositions(
    revision_docs: Sequence[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return the latest revision disposition per issue id in submission order."""

    dispositions: dict[str, dict[str, Any]] = {}
    for doc in revision_docs:
        for item in doc["items"]:
            dispositions[item["issue_id"]] = item
    return dispositions


def _check_unique_issue_ids(issues: Sequence[dict[str, Any]], *, source: str) -> None:
    seen: set[str] = set()
    duplicates: list[str] = []
    for item in issues:
        issue_id = item["id"]
        if issue_id in seen and issue_id not in duplicates:
            duplicates.append(issue_id)
        seen.add(issue_id)
    if duplicates:
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=source,
            reason="发现项存在重复 id：" + "、".join(duplicates),
            fix=["为每条发现项分配唯一的 F-xxx 编号"],
            details={"duplicate_ids": duplicates},
        )


def _check_previous_blockers_on_recheck(
    state: dict[str, Any],
    *,
    previous_blockers: dict[str, dict[str, Any]],
    current_blocker_ids: set[str],
    dispositions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return previous blocking issues that remain unresolved during recheck."""

    unresolved: list[dict[str, Any]] = []
    for issue_id, issue in sorted(previous_blockers.items()):
        if issue_id in current_blocker_ids:
            unresolved.append(
                {
                    "issue_id": issue_id,
                    "severity": issue["severity"],
                    "reason": "复核仍将该阻塞项列为未解决",
                }
            )
            continue
        disposition = dispositions.get(issue_id)
        if disposition is None:
            unresolved.append(
                {
                    "issue_id": issue_id,
                    "severity": issue["severity"],
                    "reason": "缺少针对该阻塞项的修订处置记录",
                }
            )
            continue
        status = disposition["status"]
        if status == "declined":
            unresolved.append(
                {
                    "issue_id": issue_id,
                    "severity": issue["severity"],
                    "reason": "阻塞项被标记为 declined，不能解除阻塞",
                }
            )
            continue
        if status == "accepted_limitation":
            try:
                validate_accepted_limitation(state, disposition)
            except MrpError as exc:
                unresolved.append(
                    {
                        "issue_id": issue_id,
                        "severity": issue["severity"],
                        "reason": exc.reason,
                    }
                )
    return unresolved


def prepare_review_submission(
    project_dir: Path,
    state: dict[str, Any],
    *,
    findings_file: Path,
    subject: str | Sequence[str] = "primary",
    kind: str = "initial",
) -> dict[str, Any]:
    """Validate and prepare a transactional initial review or recheck."""

    if kind not in ("initial", "recheck"):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="kind",
            reason="不支持的评审类型：" + str(kind),
            fix=["使用 initial 或 recheck"],
        )
    root = Path(project_dir).resolve()
    stale_before = invalidation.stale_reviews_for_snapshot_change(state)
    previous = latest_active_review(state)
    if kind == "recheck" and previous is None:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object="reviews",
            reason="当前没有可复核的上一轮评审记录",
            fix=["先运行 mrp review submit 提交初审"],
            next_command="mrp review submit --dir " + str(root) + " --file <findings.json>",
        )

    raw_doc = read_json_document(Path(findings_file), label="评审 findings 文件")
    resolved_subject = resolve_subject(root, state, subject)
    if "subject" in raw_doc:
        _verify_supplied_subject(
            raw_doc["subject"], resolved_subject, source=str(findings_file)
        )

    review_id = next_id("review", [item["id"] for item in state["reviews"]])
    sequence = 1 if previous is None else int(previous["sequence"]) + 1
    normalized_doc = dict(raw_doc)
    normalized_doc["schema_version"] = "2.0"
    normalized_doc["sequence"] = sequence
    normalized_doc["kind"] = kind
    normalized_doc["subject"] = resolved_subject
    if "completed_at" not in normalized_doc:
        normalized_doc["completed_at"] = utc_now()

    validate_document(normalized_doc, REVIEW_SCHEMA)
    _check_unique_issue_ids(normalized_doc["issues"], source=str(findings_file))

    current_blockers = [
        item for item in normalized_doc["issues"] if item["severity"] in BLOCKING_SEVERITIES
    ]
    current_blocker_ids = {item["id"] for item in current_blockers}

    new_blockers: list[dict[str, Any]] = []
    unresolved_previous: list[dict[str, Any]] = []
    if kind == "initial":
        outcome = "changes_required" if current_blockers else "passed"
    else:
        assert previous is not None
        prev_doc = load_review_findings(root, previous)
        prev_blockers = {
            item["id"]: item
            for item in prev_doc["issues"]
            if item["severity"] in BLOCKING_SEVERITIES
        }
        revision_docs = load_revision_documents(root, state, review_id=previous["id"])
        dispositions = _latest_dispositions(revision_docs)
        new_blockers = [
            item for item in current_blockers if item["id"] not in prev_blockers
        ]
        unresolved_previous = _check_previous_blockers_on_recheck(
            state,
            previous_blockers=prev_blockers,
            current_blocker_ids=current_blocker_ids,
            dispositions=dispositions,
        )
        if new_blockers:
            outcome = "reopened"
        elif unresolved_previous:
            outcome = "changes_required"
        else:
            outcome = "passed"

    superseded_review_ids: list[str] = []
    for existing in state["reviews"]:
        if existing["status"] != "superseded":
            existing["status"] = "superseded"
            superseded_review_ids.append(existing["id"])

    relative_path = "reviews/" + review_id + "-findings.json"
    content = _serialize_json(normalized_doc)
    coverage_record: dict[str, Any] = {
        "lenses": list(normalized_doc["coverage"]["lenses"]),
        "reviewer": normalized_doc["coverage"]["reviewer"],
    }
    if "method" in normalized_doc["coverage"]:
        coverage_record["method"] = normalized_doc["coverage"]["method"]

    review_record = {
        "id": review_id,
        "sequence": sequence,
        "kind": kind,
        "subject": resolved_subject,
        "status": "completed",
        "outcome": outcome,
        "findings_ref": relative_path,
        "coverage": coverage_record,
        "created_at": utc_now(),
        "completed_at": normalized_doc["completed_at"],
    }
    state["reviews"].append(review_record)
    state["release"]["status"] = ReleaseStatus.REVIEW.value

    return {
        "record": review_record,
        "findings": normalized_doc,
        "relative_path": relative_path,
        "content": content,
        "sha256": sha256_bytes(content),
        "ops": [transaction.FileOp(target=relative_path, content=content)],
        "outcome": outcome,
        "blockers": current_blockers,
        "new_blockers": new_blockers,
        "unresolved_previous_blockers": unresolved_previous,
        "superseded_reviews": superseded_review_ids,
        "stale_detected": stale_before,
    }


def _next_revision_path(state: dict[str, Any], review_id: str) -> str:
    existing = [item for item in state["revisions"] if item["review_id"] == review_id]
    if not existing:
        return "reviews/" + review_id + "-revision.json"
    return "reviews/" + review_id + "-revision-v" + str(len(existing) + 1) + ".json"


def prepare_revision(
    project_dir: Path,
    state: dict[str, Any],
    *,
    revision_file: Path,
) -> dict[str, Any]:
    """Validate and prepare a transactional revision record for a review."""

    root = Path(project_dir).resolve()
    raw_doc = read_json_document(Path(revision_file), label="修订记录文件")
    normalized_doc = dict(raw_doc)
    normalized_doc.setdefault("schema_version", "2.0")
    if "completed_at" not in normalized_doc:
        normalized_doc["completed_at"] = utc_now()
    validate_document(normalized_doc, REVISION_SCHEMA)

    review_id = normalized_doc["review_id"]
    review_record = find_review(state, review_id)
    if review_record is None:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=review_id,
            reason="修订记录引用的评审不存在：" + review_id,
            fix=["先提交评审，或修正 revision.json 中的 review_id"],
        )
    if review_record["status"] == "superseded":
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=review_id,
            reason="评审 " + review_id + " 已被新一轮评审替代（superseded），不能再向其追加修订",
            fix=["改为修订当前最新评审记录"],
        )

    findings_doc = load_review_findings(root, review_record)
    issue_map = {item["id"]: item for item in findings_doc["issues"]}

    seen_issues: set[str] = set()
    accepted_limitations: list[dict[str, Any]] = []
    verified_changes: list[dict[str, Any]] = []
    declined_blockers: list[str] = []

    for item in normalized_doc["items"]:
        issue_id = item["issue_id"]
        if issue_id in seen_issues:
            raise MrpError(
                ErrorCode.SCHEMA_INVALID,
                object=issue_id,
                reason="同一份修订记录中存在重复的 issue_id：" + issue_id,
                fix=["合并同一问题的处置条目后重新提交"],
            )
        seen_issues.add(issue_id)
        issue = issue_map.get(issue_id)
        if issue is None:
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=issue_id,
                reason="修订记录引用的发现项不存在于评审 " + review_id + " 中：" + issue_id,
                fix=["核对 review findings 中的 issue id"],
            )
        changed = item.get("changed_artifacts") or []
        if changed:
            verified = validate_changed_artifacts(
                root, state, changed, issue_id=issue_id
            )
            verified_changes.extend({"issue_id": issue_id, **entry} for entry in verified)
        evidence = item.get("evidence")
        has_evidence = isinstance(evidence, str) and bool(evidence.strip())
        if item["status"] == "completed" and not changed and not has_evidence:
            raise MrpError(
                ErrorCode.SCHEMA_INVALID,
                object=issue_id,
                reason="状态为 completed 的修订项必须提供 changed_artifacts 或 evidence 证据",
                fix=["补齐改前/改后产物哈希 changed_artifacts，或填写 evidence 引用"],
            )
        if item["status"] == "accepted_limitation":
            checked = validate_accepted_limitation(state, item)
            limitation = checked["limitation"]
            if not limitation.get("source_issue_id"):
                limitation["source_issue_id"] = issue_id
            if not limitation.get("decision_id"):
                limitation["decision_id"] = item["user_decision_id"]
            accepted_limitations.append(
                {
                    "issue_id": issue_id,
                    "limitation_id": limitation["id"],
                    "user_decision_id": item["user_decision_id"],
                    "reason": checked["reason"],
                }
            )
        if item["status"] == "declined" and issue["severity"] in BLOCKING_SEVERITIES:
            declined_blockers.append(issue_id)

    relative_path = _next_revision_path(state, review_id)
    content = _serialize_json(normalized_doc)
    digest = sha256_bytes(content)
    revision_record = {
        "review_id": review_id,
        "path": relative_path,
        "sha256": digest,
        "completed_at": normalized_doc["completed_at"],
    }
    state["revisions"].append(revision_record)

    existing_docs = load_revision_documents(
        root,
        {**state, "revisions": state["revisions"][:-1]},
        review_id=review_id,
    )
    existing_docs.append(normalized_doc)
    dispositions = _latest_dispositions(existing_docs)
    remaining_blockers: list[str] = []
    for issue_id, issue in sorted(issue_map.items()):
        if issue["severity"] not in BLOCKING_SEVERITIES:
            continue
        disp = dispositions.get(issue_id)
        if disp is None or disp["status"] not in RESOLVED_DISPOSITIONS:
            remaining_blockers.append(issue_id)

    return {
        "record": revision_record,
        "revision": normalized_doc,
        "relative_path": relative_path,
        "content": content,
        "sha256": digest,
        "ops": [transaction.FileOp(target=relative_path, content=content)],
        "accepted_limitations": accepted_limitations,
        "verified_changes": verified_changes,
        "declined_blockers": declined_blockers,
        "remaining_blockers": remaining_blockers,
    }


def _subject_staleness_reasons(
    project_dir: Path,
    state: dict[str, Any],
    review_record: dict[str, Any],
) -> list[str]:
    root = Path(project_dir).resolve()
    reasons: list[str] = []
    entries: list[dict[str, str]] = []
    for item in review_record["subject"]["artifacts"]:
        ref = item["ref"]
        expected_sha = item["sha256"]
        artifact = find_artifact(state, ref)
        if artifact is None:
            reasons.append("被审产物已不存在：" + ref)
            continue
        if artifact["status"] in (
            ArtifactStatus.INVALIDATED.value,
            ArtifactStatus.SUPERSEDED.value,
        ):
            reasons.append("被审产物已" + str(artifact["status"]) + "：" + ref)
            continue
        if artifact["sha256"] != expected_sha:
            reasons.append("被审产物登记哈希已变更：" + ref)
            continue
        disk_path = root / artifact["path"]
        if not disk_path.is_file():
            reasons.append("被审产物磁盘文件缺失：" + artifact["path"])
            continue
        actual_sha = sha256_file(disk_path)
        if actual_sha != expected_sha:
            reasons.append("被审产物磁盘文件被篡改：" + ref)
            continue
        entries.append({"ref": ref, "sha256": expected_sha})

    if not reasons and (
        subject_snapshot_sha256(entries) != review_record["subject"]["snapshot_sha256"]
    ):
        reasons.append("被审产物快照哈希不匹配")

    primary = set(state["release"]["primary_deliverable_ids"])
    if primary:
        covered = {item["ref"] for item in review_record["subject"]["artifacts"]}
        missing = sorted(primary - covered)
        if missing:
            reasons.append("评审主体未覆盖当前全部主交付物：" + "、".join(missing))
    return reasons


def compute_release_blockers(
    project_dir: Path,
    state: dict[str, Any],
) -> dict[str, Any]:
    """Recompute review validity, blockers and disclosure rules for finalize."""

    root = Path(project_dir).resolve()
    blockers: list[dict[str, Any]] = []
    stale_reviews: list[str] = []
    open_blockers: list[str] = []
    undisclosed_limitations: list[str] = []

    review = latest_active_review(state)
    if review is None:
        blockers.append(
            {
                "code": ErrorCode.REVIEW_BLOCKERS_OPEN.value,
                "ref": "reviews",
                "reason": "尚未完成任何评审记录",
            }
        )
        return {
            "ok": False,
            "latest_review": None,
            "stale_reviews": stale_reviews,
            "open_blockers": open_blockers,
            "undisclosed_limitations": undisclosed_limitations,
            "blockers": blockers,
        }

    stale_reasons = _subject_staleness_reasons(root, state, review)
    if review["status"] == "stale":
        stale_reasons.insert(0, "评审状态已标记为 stale")
    if stale_reasons:
        stale_reviews.append(review["id"])
        for reason in stale_reasons:
            blockers.append(
                {
                    "code": ErrorCode.REVIEW_SUBJECT_STALE.value,
                    "ref": review["id"],
                    "reason": reason,
                }
            )

    if review["outcome"] != "passed":
        blockers.append(
            {
                "code": ErrorCode.REVIEW_BLOCKERS_OPEN.value,
                "ref": review["id"],
                "reason": "最新评审结论为 " + str(review["outcome"]) + "，尚未通过",
            }
        )

    findings_doc = load_review_findings(root, review)
    # Gather revisions from all reviews in case a previous round accepted a limitation
    # or resolved a blocker that carried forward.
    revision_docs = load_revision_documents(root, state)
    dispositions = _latest_dispositions(revision_docs)

    for issue in findings_doc["issues"]:
        if issue["severity"] not in BLOCKING_SEVERITIES:
            continue
        issue_id = issue["id"]
        disp = dispositions.get(issue_id)
        if disp is None:
            open_blockers.append(issue_id)
            blockers.append(
                {
                    "code": ErrorCode.REVIEW_BLOCKERS_OPEN.value,
                    "ref": issue_id,
                    "reason": "阻塞项尚未完成修订处置：" + issue_id,
                }
            )
        elif disp["status"] == "declined":
            open_blockers.append(issue_id)
            blockers.append(
                {
                    "code": ErrorCode.REVIEW_BLOCKERS_OPEN.value,
                    "ref": issue_id,
                    "reason": "阻塞项被标记为 declined，仍未解决：" + issue_id,
                }
            )
        elif disp["status"] == "accepted_limitation":
            try:
                validate_accepted_limitation(state, disp)
            except MrpError as exc:
                open_blockers.append(issue_id)
                blockers.append(
                    {
                        "code": ErrorCode.LIMITATION_UNDISCLOSED.value,
                        "ref": issue_id,
                        "reason": exc.reason,
                    }
                )

    for doc in revision_docs:
        for item in doc["items"]:
            if item["status"] != "accepted_limitation":
                continue
            try:
                checked = validate_accepted_limitation(state, item)
            except MrpError as exc:
                undisclosed_limitations.append(item.get("limitation_id") or item["issue_id"])
                blockers.append(
                    {
                        "code": ErrorCode.LIMITATION_UNDISCLOSED.value,
                        "ref": item["issue_id"],
                        "reason": exc.reason,
                    }
                )
                continue
            limitation = checked["limitation"]
            disclosed = [
                ref
                for ref in limitation.get("disclosed_in", [])
                if _is_valid_disclosure_ref(state, ref)
            ]
            if not disclosed:
                undisclosed_limitations.append(limitation["id"])
                blockers.append(
                    {
                        "code": ErrorCode.LIMITATION_UNDISCLOSED.value,
                        "ref": limitation["id"],
                        "reason": "限制项 " + limitation["id"] + " 尚未披露到当前有效报告产物",
                    }
                )

    for limitation in state["limitations"]:
        if limitation["status"] != "active":
            continue
        disclosed = [
            ref
            for ref in limitation.get("disclosed_in", [])
            if _is_valid_disclosure_ref(state, ref)
        ]
        if not disclosed and limitation["id"] not in undisclosed_limitations:
            undisclosed_limitations.append(limitation["id"])
            blockers.append(
                {
                    "code": ErrorCode.LIMITATION_UNDISCLOSED.value,
                    "ref": limitation["id"],
                    "reason": "active 限制项 " + limitation["id"] + " 尚未在报告产物中披露",
                }
            )

    return {
        "ok": not blockers,
        "latest_review": {
            "id": review["id"],
            "sequence": review["sequence"],
            "kind": review["kind"],
            "status": review["status"],
            "outcome": review["outcome"],
            "snapshot_sha256": review["subject"]["snapshot_sha256"],
        },
        "stale_reviews": stale_reviews,
        "open_blockers": sorted(set(open_blockers)),
        "undisclosed_limitations": sorted(set(undisclosed_limitations)),
        "blockers": blockers,
    }


def _is_valid_disclosure_ref(state: dict[str, Any], ref: str) -> bool:
    artifact = find_artifact(state, ref)
    if artifact is None:
        return False
    return is_current_artifact(artifact["status"])


def review_status_summary(project_dir: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Return the read-only review status summary for a project."""

    root = Path(project_dir).resolve()
    working_state = json.loads(json.dumps(state))
    detected_stale = invalidation.stale_reviews_for_snapshot_change(working_state)
    release_check = compute_release_blockers(root, working_state)
    latest = latest_active_review(working_state)
    return {
        "project_dir": str(root),
        "latest_review": latest,
        "reviews": [
            {
                "id": item["id"],
                "sequence": item["sequence"],
                "kind": item["kind"],
                "status": item["status"],
                "outcome": item["outcome"],
                "findings_ref": item["findings_ref"],
                "snapshot_sha256": item["subject"]["snapshot_sha256"],
                "coverage": item["coverage"],
                "completed_at": item["completed_at"],
            }
            for item in working_state["reviews"]
        ],
        "revisions": list(working_state["revisions"]),
        "limitations": list(working_state["limitations"]),
        "stale_detected": detected_stale,
        "release_check": release_check,
    }
