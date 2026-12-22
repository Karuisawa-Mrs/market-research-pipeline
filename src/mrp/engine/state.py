"""Project state loading, validation and the v2 project directory shape.

Design section 3.1 fixes the directory shape, design section 3.2 fixes the
state skeleton. This module owns:

* the directory layout constants and the lazy directory creation rules;
* the empty-state factory used by mrp init;
* loading and saving project.json with Schema 2.0 validation;
* rejecting v1 state files with LEGACY_PROJECT_UNSUPPORTED;
* the integrity check that compares registered hashes with the files on disk.

Only project.json is a commit point. Every other write goes through the
transaction engine.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_file
from mrp.engine.schemas import STATE_SCHEMA, validate_document

STATE_FILE = "project.json"
LEGACY_STATE_FILE = "project-state.json"
STATE_SCHEMA_VERSION = "2.0"

PROJECT_DIRECTORIES: tuple[str, ...] = (
    "inputs",
    "drafts",
    "plans",
    "artifacts",
    "deliverables",
    "reviews",
    "logs",
    ".mrp/tx",
)

DELIVERABLE_DIRECTORIES: tuple[str, ...] = (
    "deliverables/figures",
    "deliverables/tables",
)

TRACK_ROW_MARKER = {"column": "_data_origin", "value": "simulated"}

GATES: tuple[str, ...] = ("purpose", "design", "data", "method", "inference", "release")
MODES: tuple[str, ...] = (
    "full-survey",
    "design",
    "analyze",
    "forecast",
    "review",
    "pipeline-test",
)

_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


def utc_now() -> str:
    """Return the current UTC timestamp in ISO 8601 form."""

    return datetime.now(UTC).isoformat()


def slugify(text: str) -> str:
    """Return a lowercase ASCII slug for a project title."""

    slug = _SLUG_PATTERN.sub("-", text.strip().lower()).strip("-")
    return slug or "project"


def project_id_for(title: str) -> str:
    """Return a unique project identifier derived from the title."""

    return slugify(title) + "-" + uuid.uuid4().hex[:8]


def state_path(project_dir: Path) -> Path:
    """Return the state file path of a project directory."""

    return Path(project_dir).resolve() / STATE_FILE


def ensure_project_dirs(
    project_dir: Path,
    *,
    directories: Iterable[str] = PROJECT_DIRECTORIES,
) -> None:
    """Create the project directory shape (idempotent)."""

    root = Path(project_dir).resolve()
    for name in directories:
        (root / name).mkdir(parents=True, exist_ok=True)


def empty_state(
    title: str,
    mode: str = "full-survey",
    *,
    audience_profile: str = "academic",
    runtime_version: str | None = None,
) -> dict[str, Any]:
    """Return the initial Schema 2.0 state skeleton."""

    if runtime_version is None:
        runtime_version = __version__

    if mode not in MODES:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--mode",
            reason="未知的项目模式：" + str(mode),
            fix=["使用下列模式之一：" + "、".join(MODES)],
        )
    if audience_profile not in ("academic", "professional"):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--profile",
            reason="未知的受众画像：" + str(audience_profile),
            fix=["使用 academic 或 professional"],
        )
    now = utc_now()
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "project_id": project_id_for(title),
        "title": title,
        "revision": 0,
        "runtime_version": runtime_version,
        "created_at": now,
        "updated_at": now,
        "mode": mode,
        "mode_history": [{"from": None, "to": mode, "decision_id": None, "at": now}],
        "audience_profile": audience_profile,
        "release": {
            "status": "draft",
            "release_class": None,
            "primary_deliverable_ids": [],
            "release_decision_id": None,
            "manifest_artifact_id": None,
            "finalized_at": None,
        },
        "tracks": {
            "mode": "undecided",
            "analysis": None,
            "rehearsal": None,
        },
        "decisions": [],
        "interview": {
            "unknowns": [],
            "pending_unknown_id": None,
            "counts": {"total_asked": 0, "per_gate": {gate: 0 for gate in GATES}},
            "limits": {"total": 40, "per_gate": 8},
            "limit_hit": False,
        },
        "inputs": [],
        "plans": [],
        "artifacts": [],
        "reviews": [],
        "revisions": [],
        "limitations": [],
        "events": {"log": "logs/events.jsonl", "last_seq": 0},
    }


def _legacy_error(project_dir: Path) -> MrpError:
    return MrpError(
        ErrorCode.LEGACY_PROJECT_UNSUPPORTED,
        object=str(Path(project_dir).resolve()),
        reason="检测到 v1 项目状态文件 project-state.json，v2 不读取也不迁移旧状态",
        fix=[
            "使用 market-research-pipeline 1.1.0 打开该项目以读取历史状态",
            "或在 v2 中重新 init 并用原始输入重建项目",
        ],
        details={"legacy_state": LEGACY_STATE_FILE},
    )


def load_state(project_dir: Path) -> dict[str, Any]:
    """Load, validate and return the Schema 2.0 state of a project."""

    root = Path(project_dir).resolve()
    path = root / STATE_FILE
    if not path.is_file():
        if (root / LEGACY_STATE_FILE).is_file():
            raise _legacy_error(root)
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(path),
            reason="项目状态文件不存在：" + str(path),
            fix=["先运行 mrp init --dir <project> 创建项目", "或指向已有的 v2 项目目录"],
            next_command="mrp init --dir " + str(root) + " --title <title> --mode <mode>",
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(path),
            reason="项目状态文件不是有效的 UTF-8 JSON：" + str(exc),
            fix=["从版本控制或备份恢复 project.json", "不要手工转码或编辑状态文件"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(path),
            reason="无法读取项目状态文件：" + str(exc),
            fix=["检查文件权限或磁盘状态后重试"],
        ) from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(path),
            reason="项目状态文件不是合法 JSON：" + str(exc),
            fix=[
                "从版本控制或备份恢复 project.json",
                "不要手工编辑状态文件；状态只能由 mrp 命令写入",
            ],
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    version = document.get("schema_version") if isinstance(document, dict) else None
    if version in ("1.0", "1.1"):
        raise _legacy_error(root)
    if version != STATE_SCHEMA_VERSION:
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object=str(path),
            reason="不支持的状态 schema_version：" + str(version),
            fix=["使用与该状态匹配的 mrp 运行时版本"],
        )
    validate_document(document, STATE_SCHEMA)
    _validate_state_consistency(document)
    return document


def _validate_state_consistency(state: dict[str, Any]) -> None:
    """Check cross-field invariants that JSON Schema cannot express."""

    plan_ids = [item["id"] for item in state["plans"]]
    if len(plan_ids) != len(set(plan_ids)):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object="state.plans",
            reason="状态中存在重复的计划标识",
            fix=["检查注册表写入逻辑，保证计划 id 唯一"],
        )
    artifact_ids = [item["id"] for item in state["artifacts"]]
    if len(artifact_ids) != len(set(artifact_ids)):
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object="state.artifacts",
            reason="状态中存在重复的产物标识",
            fix=["检查注册表写入逻辑，保证产物 id 唯一"],
        )
    known_artifacts = set(artifact_ids)
    for artifact in state["artifacts"]:
        unknown = [ref for ref in artifact["depends_on"] if ref not in known_artifacts]
        if unknown:
            raise MrpError(
                ErrorCode.SCHEMA_INVALID,
                object=artifact["id"],
                reason="产物依赖了不存在的产物：" + "、".join(unknown),
                fix=["修复依赖登记，或先登记被依赖的产物"],
            )
    known_plans = set(plan_ids)
    for artifact in state["artifacts"]:
        plan_id = artifact["produced_by"]["plan_id"]
        if plan_id is not None and plan_id not in known_plans:
            raise MrpError(
                ErrorCode.SCHEMA_INVALID,
                object=artifact["id"],
                reason="产物引用了不存在的计划：" + plan_id,
                fix=["修复生产来源登记"],
            )
    decision_ids = {item["id"] for item in state["decisions"]}
    for decision in state["decisions"]:
        unknown = [ref for ref in decision["depends_on"] if ref not in decision_ids]
        if unknown:
            raise MrpError(
                ErrorCode.SCHEMA_INVALID,
                object=decision["id"],
                reason="决策依赖了不存在的决策：" + "、".join(unknown),
                fix=["修复决策依赖登记"],
            )
    unknown_ids = {item["id"] for item in state["interview"]["unknowns"]}
    pending = state["interview"]["pending_unknown_id"]
    if pending is not None and pending not in unknown_ids:
        raise MrpError(
            ErrorCode.SCHEMA_INVALID,
            object="state.interview.pending_unknown_id",
            reason="待答未知项 id 不存在于访谈记录中：" + str(pending),
            fix=["重新登记待答未知项"],
        )


def save_state(project_dir: Path, state: dict[str, Any]) -> None:
    """Validate and write the state file (used by the transaction engine)."""

    validate_document(state, STATE_SCHEMA)
    _validate_state_consistency(state)
    from mrp.engine.paths import write_text_atomic

    path = state_path(project_dir)
    payload = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    write_text_atomic(path, payload)


def integrity_report(project_dir: Path, state: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare registered hashes with the files on disk.

    The report lists missing and tampered files; the engine turns them into
    invalidated artifacts and stale reviews. Nothing is repaired silently.
    """

    root = Path(project_dir).resolve()
    problems: list[dict[str, Any]] = []
    for entry in state["inputs"]:
        problems.extend(
            _check_entry(root, entry["id"], entry["path"], entry["sha256"], "input")
        )
    for entry in state["plans"]:
        problems.extend(
            _check_entry(root, entry["id"], entry["path"], entry["sha256"], "plan")
        )
    for entry in state["artifacts"]:
        # Retired history stays in the registry, but a canonical deliverable
        # path (for example deliverables/report.docx) may be re-rendered under
        # a new artifact id; only current artifacts are integrity-checked.
        if entry["status"] in ("superseded", "invalidated"):
            continue
        problems.extend(
            _check_entry(root, entry["id"], entry["path"], entry["sha256"], "artifact")
        )
    return problems


def _check_entry(
    root: Path,
    ref: str,
    relative_path: str,
    expected_sha256: str,
    kind: str,
) -> list[dict[str, Any]]:
    path = root / relative_path
    if not path.is_file():
        return [{"ref": ref, "kind": kind, "path": relative_path, "problem": "missing"}]
    actual = sha256_file(path)
    if actual != expected_sha256:
        return [
            {
                "ref": ref,
                "kind": kind,
                "path": relative_path,
                "problem": "tampered",
                "expected_sha256": expected_sha256,
                "actual_sha256": actual,
            }
        ]
    return []
