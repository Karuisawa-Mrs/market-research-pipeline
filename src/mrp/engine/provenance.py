"""Data track provenance gate (design section 5).

Design section 5.2 lists eight cross checks that every executing command must
pass before it writes anything:

1. input ownership: the dataset must be registered and must be the current
   analysis track dataset or a derivative on its provenance chain;
2. hash consistency: the file on disk must still hash to the registered
   digest; a mismatch is reported as HASH_MISMATCH and never repaired
   silently;
3. row markers: a simulated dataset must carry the row marker column on every
   row and must carry the simulation plan hash column; a real dataset must
   carry neither;
4. registered origin: the origin of a registered input must agree with the
   track that uses it;
5. simulation audit: a simulated dataset must be bound to a simulation audit
   whose plan hash, output hash and questionnaire/sampling hashes agree with
   the registry;
6. quality chain: a cleaned dataset records its parent dataset and its
   quality plan, and the row marker columns survive the cleaning unchanged;
7. track consistency: an evidence release may not use a simulated dataset and
   the two tracks may never be merged into one plan;
8. result binding: the artifacts a report references must still be valid and
   must belong to the current track.

Every check runs in the "validate first" phase of the transaction engine, so a
conflict leaves the project untouched and exits with code 3.

The module is pure: it reads the state and the files and either returns a
report or raises a structured MrpError. It never writes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_file

__all__ = [
    "MARKER_COLUMNS",
    "RELEASE_CLASS_BY_ORIGIN",
    "ROW_MARKER_COLUMN",
    "ROW_MARKER_VALUE",
    "SIMULATION_PLAN_HASH_COLUMN",
    "TRACK_MODE_BY_ORIGIN",
    "ProvenanceReport",
    "audit_simulation_chain",
    "check_quality_chain",
    "check_result_bindings",
    "check_row_markers",
    "check_track_consistency",
    "resolve_dataset",
    "verify_dataset",
    "verify_input_hashes",
]


#: The row marker column of a simulated dataset and the value it must carry.
ROW_MARKER_COLUMN = "_data_origin"
ROW_MARKER_VALUE = "simulated"
#: The column that binds a simulated row to the confirmed simulation plan.
SIMULATION_PLAN_HASH_COLUMN = "_simulation_plan_sha256"
#: The columns that carry the provenance of a simulated row.
MARKER_COLUMNS: tuple[str, ...] = (ROW_MARKER_COLUMN, SIMULATION_PLAN_HASH_COLUMN)

#: The release class of every track mode (design section 5.1).
RELEASE_CLASS_BY_ORIGIN: dict[str, str] = {
    "real": "evidence",
    "simulated": "rehearsal",
}

#: The track mode that results from a track whose origin is given.
TRACK_MODE_BY_ORIGIN: dict[str, str] = {
    "real": "real",
    "simulated": "simulated_rehearsal",
}


@dataclass
class ProvenanceReport:
    """The outcome of a successful provenance check."""

    dataset_input_id: str | None = None
    origin: str | None = None
    track: str = "none"
    release_class: str | None = None
    provenance_chain: list[str] = field(default_factory=list)
    simulation_audit_id: str | None = None
    row_marker_verified: bool = False
    checks: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Render the report as a plain dictionary."""

        return {
            "dataset_input_id": self.dataset_input_id,
            "origin": self.origin,
            "track": self.track,
            "release_class": self.release_class,
            "provenance_chain": list(self.provenance_chain),
            "simulation_audit_id": self.simulation_audit_id,
            "row_marker_verified": self.row_marker_verified,
            "checks": list(self.checks),
            "details": dict(self.details),
        }


def _find_input(state: dict[str, Any], input_id: str) -> dict[str, Any] | None:
    """Return one registered input record by id."""

    for entry in state["inputs"]:
        if entry["id"] == input_id:
            return entry
    return None


def _find_artifact(state: dict[str, Any], artifact_id: str) -> dict[str, Any] | None:
    """Return one registered artifact record by id."""

    for entry in state["artifacts"]:
        if entry["id"] == artifact_id:
            return entry
    return None


def _conflict(
    code: ErrorCode,
    object_name: str,
    reason: str,
    fix: list[str],
    *,
    next_command: str | None = None,
    details: dict[str, Any] | None = None,
) -> MrpError:
    """Build the structured error of a provenance conflict."""

    return MrpError(
        code,
        object=object_name,
        reason=reason,
        fix=fix,
        next_command=next_command,
        details=details,
    )


def verify_input_hashes(
    state: dict[str, Any],
    project_dir: Path,
    input_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return every registered input whose file no longer matches its digest.

    The check never repairs anything: the caller reports the mismatch and
    refuses to execute.
    """

    root = Path(project_dir).resolve()
    wanted = set(input_ids) if input_ids is not None else None
    problems: list[dict[str, Any]] = []
    for entry in state["inputs"]:
        if wanted is not None and entry["id"] not in wanted:
            continue
        path = root / entry["path"]
        if not path.is_file():
            problems.append(
                {
                    "ref": entry["id"],
                    "path": entry["path"],
                    "problem": "missing",
                    "expected_sha256": entry["sha256"],
                }
            )
            continue
        actual = sha256_file(path)
        if actual != entry["sha256"]:
            problems.append(
                {
                    "ref": entry["id"],
                    "path": entry["path"],
                    "problem": "tampered",
                    "expected_sha256": entry["sha256"],
                    "actual_sha256": actual,
                }
            )
    return problems


def _bad_lineage(
    object_name: str,
    reason: str,
    *,
    details: dict[str, Any] | None = None,
) -> MrpError:
    return _conflict(
        ErrorCode.PROVENANCE_AUDIT_MISMATCH,
        object_name,
        reason,
        [
            "用 mrp quality 从已登记的父数据重新生成衍生数据集",
            "不要手工编辑输入登记、父链或模拟审计",
        ],
        details=details,
    )


def resolve_input_lineage(state: dict[str, Any], input_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the registered input chain from the generation root to ``input_entry``.

    Parent links are registry metadata, not disk content. A missing parent,
    mixed origin or cycle is therefore an evidence conflict rather than a
    silently shortened chain.
    """

    lineage = [input_entry]
    seen = {str(input_entry["id"])}
    cursor = input_entry
    while True:
        parent_id = (cursor.get("provenance") or {}).get("parent_input_id")
        if not parent_id:
            break
        parent_id = str(parent_id)
        if parent_id in seen:
            raise _bad_lineage(
                str(cursor.get("path") or cursor.get("id")),
                "输入谱系出现循环父链，无法确定模拟生成根",
                details={"input_id": cursor.get("id"), "parent_input_id": parent_id},
            )
        parent = _find_input(state, parent_id)
        if parent is None:
            raise _bad_lineage(
                str(cursor.get("path") or cursor.get("id")),
                "衍生输入的父数据未登记：" + parent_id,
                details={"input_id": cursor.get("id"), "parent_input_id": parent_id},
            )
        if parent.get("origin") != cursor.get("origin"):
            raise _bad_lineage(
                str(cursor.get("path") or cursor.get("id")),
                "衍生输入与父数据的来源不一致：" + str(parent.get("origin")) + " → " + str(cursor.get("origin")),
                details={
                    "input_id": cursor.get("id"),
                    "parent_input_id": parent_id,
                    "parent_origin": parent.get("origin"),
                    "origin": cursor.get("origin"),
                },
            )
        seen.add(parent_id)
        lineage.append(parent)
        cursor = parent
    lineage.reverse()
    return lineage


def _lineage_ancestor_ids(state: dict[str, Any], input_entry: dict[str, Any]) -> list[str]:
    return [str(item["id"]) for item in resolve_input_lineage(state, input_entry)[:-1]]


def _read_frame(path: Path) -> Any:
    """Read a dataset into a dataframe, converting failures into errors."""

    import pandas as pd

    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            return pd.read_csv(path)
        if suffix in {".xlsx", ".xlsm", ".xls"}:
            return pd.read_excel(path, sheet_name=0)
        if suffix == ".sav":
            try:
                import pyreadstat  # type: ignore
            except ImportError as exc:
                raise MrpError(
                    ErrorCode.DEPENDENCY_MISSING,
                    object=str(path),
                    reason="读取 SAV 文件需要可选依赖 pyreadstat",
                    fix=[
                        "运行 python -m pip install pyreadstat",
                        "或先把数据导出为 CSV/XLSX 再登记",
                    ],
                    exit_code=6,
                ) from exc
            frame, _metadata = pyreadstat.read_sav(str(path))
            return frame
    except MrpError:
        raise
    except Exception as exc:  # noqa: BLE001 - boundary converts IO failures
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(path),
            reason="无法读取数据文件：" + str(exc),
            fix=["确认文件格式与编码，或先转换为 CSV 再登记"],
        ) from exc
    raise MrpError(
        ErrorCode.INVALID_ARGUMENT,
        object=str(path),
        reason="不支持的数据文件格式：" + suffix,
        fix=["使用 CSV、XLSX，或启用可选依赖后使用 SAV"],
    )


def check_row_markers(
    frame: Any,
    *,
    origin: str,
    object_name: str,
    expected_plan_sha256: str | None = None,
) -> dict[str, Any]:
    """Check the row markers of a dataset (design section 5.2 item 3).

    A simulated dataset must carry the origin marker on every row and the
    simulation plan hash column. A real dataset must carry neither of them.
    A dataset that mixes both is refused: a forged mixture is the failure
    this check exists for.
    """

    columns = list(frame.columns)
    has_origin = ROW_MARKER_COLUMN in columns
    has_plan = SIMULATION_PLAN_HASH_COLUMN in columns

    if origin == "simulated":
        if not has_origin:
            raise _conflict(
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                object_name,
                "模拟数据集缺少行级标记列 " + ROW_MARKER_COLUMN,
                [
                    "重新用 mrp simulate 生成模拟数据集",
                    "不要手工编辑已登记的模拟数据",
                ],
                details={"missing_columns": [ROW_MARKER_COLUMN]},
            )
        if not has_plan:
            raise _conflict(
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                object_name,
                "模拟数据集缺少行级标记列 " + SIMULATION_PLAN_HASH_COLUMN,
                [
                    "重新用 mrp simulate 生成模拟数据集",
                    "清洗过程必须原样保留模拟标记列",
                ],
                details={"missing_columns": [SIMULATION_PLAN_HASH_COLUMN]},
            )
        marker_values = frame[ROW_MARKER_COLUMN].astype(str)
        bad = marker_values[marker_values != ROW_MARKER_VALUE]
        if len(bad):
            raise _conflict(
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                object_name,
                "模拟数据集有 " + str(len(bad)) + " 行的行级标记不是 " + ROW_MARKER_VALUE,
                [
                    "重新用 mrp simulate 生成模拟数据集",
                    "不要手工修改已登记数据的行级标记",
                ],
                details={
                    "invalid_rows": int(len(bad)),
                    "column": ROW_MARKER_COLUMN,
                    "expected": ROW_MARKER_VALUE,
                },
            )
        plan_values = frame[SIMULATION_PLAN_HASH_COLUMN].astype(str)
        empty_plan = plan_values[plan_values.str.strip() == ""]
        if len(empty_plan):
            raise _conflict(
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                object_name,
                "模拟数据集有 " + str(len(empty_plan)) + " 行缺少模拟计划哈希",
                [
                    "重新用 mrp simulate 生成模拟数据集",
                    "清洗过程必须原样保留模拟计划哈希列",
                ],
                details={
                    "invalid_rows": int(len(empty_plan)),
                    "column": SIMULATION_PLAN_HASH_COLUMN,
                },
            )
        if expected_plan_sha256:
            mismatched = plan_values[plan_values != expected_plan_sha256]
            if len(mismatched):
                raise _conflict(
                    ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                    object_name,
                    "模拟数据集有 "
                    + str(len(mismatched))
                    + " 行的模拟计划哈希与登记值不一致",
                    [
                        "确认模拟计划版本是否被替换",
                        "重新生成模拟数据集以匹配已确认的模拟计划",
                    ],
                    details={
                        "invalid_rows": int(len(mismatched)),
                        "column": SIMULATION_PLAN_HASH_COLUMN,
                        "expected_sha256": expected_plan_sha256,
                    },
                )
        return {
            "row_marker_verified": True,
            "rows": int(len(frame)),
            "marker_column": ROW_MARKER_COLUMN,
            "marker_value": ROW_MARKER_VALUE,
            "plan_hash_column": SIMULATION_PLAN_HASH_COLUMN,
        }

    present = [name for name in MARKER_COLUMNS if name in columns]
    if present:
        raise _conflict(
            ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
            object_name,
            "真实数据集中出现了模拟行级标记列：" + "、".join(present),
            [
                "确认该文件是否由模拟流程生成",
                "真实证据数据不得携带模拟标记列",
            ],
            details={"unexpected_columns": present},
        )
    return {
        "row_marker_verified": True,
        "rows": int(len(frame)),
        "marker_column": None,
        "marker_value": None,
    }


def audit_simulation_chain(
    state: dict[str, Any],
    project_dir: Path,
    *,
    input_entry: dict[str, Any],
    audit_artifact_id: str | None = None,
) -> dict[str, Any]:
    """Check the generation audit that roots a simulated dataset's lineage.

    The audit certifies the original ``simulate`` output. For a quality-derived
    input the audit is checked against the generation root; the derived file
    is bound to that root by the cumulative quality chain instead of being
    compared with the original output hash. The audit must be registered, its
    plan and questionnaire/sampling hashes must agree with the registry, and
    its output hash must equal the root input's registered file hash.
    """

    root = Path(project_dir).resolve()
    lineage = resolve_input_lineage(state, input_entry)
    root_entry = lineage[0]
    if audit_artifact_id is None:
        audit_artifact_id = root_entry.get("simulation_audit_id")
    artifact_id = audit_artifact_id
    if not artifact_id:
        raise _conflict(
            ErrorCode.PROVENANCE_SIMULATION_UNVERIFIED,
            input_entry["path"],
            "模拟数据集没有绑定模拟审计产物，无法证明它由已确认的模拟流程生成",
            [
                "用 mrp simulate 重新生成模拟数据集与审计",
                "外部自带的 simulated 数据只能在 inspect 阶段查看，不能成为分析轨数据集",
            ],
            details={"input_id": root_entry["id"]},
        )
    artifact = _find_artifact(state, str(artifact_id))
    if artifact is None:
        raise _conflict(
            ErrorCode.PROVENANCE_SIMULATION_UNVERIFIED,
            str(artifact_id),
            "模拟数据集绑定的审计产物不存在：" + str(artifact_id),
            ["用 mrp simulate 重新生成模拟数据集与审计"],
            details={"input_id": input_entry["id"], "audit_id": str(artifact_id)},
        )
    audit_path = root / artifact["path"]
    if not audit_path.is_file():
        raise _conflict(
            ErrorCode.PROVENANCE_AUDIT_MISMATCH,
            artifact["path"],
            "模拟审计产物缺失：" + artifact["path"],
            ["从备份恢复该审计产物，或用 mrp simulate 重新生成"],
            details={"audit_id": str(artifact_id)},
        )
    actual_audit_hash = sha256_file(audit_path)
    if actual_audit_hash != artifact["sha256"]:
        raise _conflict(
            ErrorCode.HASH_MISMATCH,
            artifact["path"],
            "模拟审计产物在登记后被修改",
            ["从备份恢复该审计产物，或用 mrp simulate 重新生成"],
            details={
                "audit_id": str(artifact_id),
                "expected_sha256": artifact["sha256"],
                "actual_sha256": actual_audit_hash,
            },
        )
    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise _conflict(
            ErrorCode.PROVENANCE_AUDIT_MISMATCH,
            artifact["path"],
            "模拟审计产物不是合法 JSON：" + str(exc),
            ["用 mrp simulate 重新生成模拟审计"],
            details={"audit_id": str(artifact_id)},
        ) from exc

    mismatches: list[dict[str, Any]] = []
    # The developer-only forecast fixture is a scenario-based rehearsal (no
    # questionnaire/simulation plan). Its narrow exemption must be confirmed
    # by the registered provenance record and artifact producer, never by a
    # self-asserted string inside user-controlled audit JSON alone.
    root_provenance = root_entry.get("provenance") or {}
    artifact_producer = str((artifact.get("produced_by") or {}).get("command") or "")
    is_builtin_scenario_fixture = (
        artifact.get("kind") == "simulation_audit"
        and artifact_producer == "fixture"
        and root_provenance.get("simulation_plan_id") is None
        and root_provenance.get("questionnaire_plan_sha256") is None
        and root_provenance.get("sampling_plan_sha256") is None
        and str(root_provenance.get("simulation_plan_sha256") or "")
        == str(audit.get("simulation_plan_sha256") or "")
        and audit.get("generator") == "mrp fixture --kind forecast"
        and audit.get("simulation_plan_id") is None
        and audit.get("questionnaire_sha256") is None
        and audit.get("sampling_sha256") is None
    )
    required_fields = (
        ("output", "output_sha256", "data_origin", "simulation_plan_sha256")
        if is_builtin_scenario_fixture
        else (
            "output",
            "output_sha256",
            "simulation_plan_id",
            "simulation_plan_sha256",
            "questionnaire_sha256",
            "sampling_sha256",
        )
    )
    for field_name in required_fields:
        if not str(audit.get(field_name) or "").strip():
            mismatches.append({"field": field_name, "reason": "required_field_missing"})
    output_path = root / root_entry["path"]
    current_output_hash = sha256_file(output_path) if output_path.is_file() else None
    expected_output_hash = str(audit.get("output_sha256") or "")
    if expected_output_hash and expected_output_hash != current_output_hash:
        mismatches.append(
            {
                "field": "output_sha256",
                "input_id": root_entry["id"],
                "expected_sha256": expected_output_hash,
                "actual_sha256": current_output_hash,
            }
        )
    if audit.get("data_origin") != "simulated":
        mismatches.append(
            {
                "field": "data_origin",
                "expected": "simulated",
                "actual": audit.get("data_origin"),
            }
        )
    declared_output = str(audit.get("output") or "").replace("\\", "/")
    if declared_output and declared_output != str(root_entry["path"]).replace("\\", "/"):
        mismatches.append(
            {
                "field": "output",
                "expected": root_entry["path"],
                "actual": audit.get("output"),
            }
        )

    def _registered_plan(field_name: str, plan_type: str, *, plan_id_field: bool = False) -> dict[str, Any] | None:
        declared = str(audit.get(field_name) or "").strip()
        if not declared:
            return None
        if plan_id_field:
            entry = next((item for item in state["plans"] if item["id"] == declared), None)
            if entry is None or entry.get("type") != plan_type:
                mismatches.append({"field": field_name, "reason": "计划未登记或类型不符", "value": declared})
                return None
        else:
            matches = [item for item in state["plans"] if item.get("type") == plan_type and item.get("sha256") == declared]
            if not matches:
                mismatches.append({"field": field_name, "reason": "登记的计划中找不到该哈希", "expected_sha256": declared})
                return None
            entry = matches[0]
        if entry.get("status") != "confirmed":
            mismatches.append({"field": field_name, "reason": "计划不是已确认版本", "plan_id": entry.get("id")})
        if not plan_id_field and entry.get("sha256") != declared:
            mismatches.append({"field": field_name, "reason": "登记哈希与声明不一致", "plan_id": entry.get("id")})
        plan_file = root / str(entry.get("path") or "")
        actual_plan_hash = sha256_file(plan_file) if plan_file.is_file() else None
        if actual_plan_hash != entry.get("sha256"):
            mismatches.append(
                {
                    "field": field_name,
                    "reason": "计划文件缺失或与登记哈希不一致",
                    "plan_id": entry.get("id"),
                    "expected_sha256": entry.get("sha256"),
                    "actual_sha256": actual_plan_hash,
                }
            )
        return entry

    if not is_builtin_scenario_fixture:
        plan_entry = _registered_plan("simulation_plan_id", "simulation", plan_id_field=True)
        plan_hash_field = str(audit.get("simulation_plan_sha256") or "").strip()
        if plan_entry is not None and plan_hash_field and plan_hash_field != plan_entry.get("sha256"):
            mismatches.append(
                {
                    "field": "simulation_plan_sha256",
                    "expected_sha256": plan_entry.get("sha256"),
                    "actual": plan_hash_field,
                }
            )
        elif plan_entry is None and plan_hash_field:
            mismatches.append({"field": "simulation_plan_sha256", "reason": "所属模拟计划不合法", "declared": plan_hash_field})
        _registered_plan("questionnaire_sha256", "questionnaire")
        _registered_plan("sampling_sha256", "sampling")
    if mismatches:
        raise _conflict(
            ErrorCode.PROVENANCE_AUDIT_MISMATCH,
            artifact["path"],
            "模拟审计与登记信息不一致：" + str(len(mismatches)) + " 项不符",
            [
                "用 mrp simulate 重新生成模拟数据集与审计",
                "不要手工编辑已登记的模拟审计文件",
            ],
            details={"audit_id": str(artifact_id), "mismatches": mismatches},
        )
    return {
        "audit_id": str(artifact_id),
        "audit_path": artifact["path"],
        "simulation_plan_sha256": audit.get("simulation_plan_sha256"),
        "output_sha256": expected_output_hash,
        "root_input_id": root_entry["id"],
        "input_id": input_entry["id"],
        "lineage": [str(item["id"]) for item in lineage],
        "derived": len(lineage) > 1,
    }


def check_quality_chain(
    state: dict[str, Any],
    *,
    input_entry: dict[str, Any],
    parent_frame: Any | None = None,
    child_frame: Any | None = None,
    project_dir: Path | None = None,
) -> dict[str, Any]:
    """Check one quality-derived edge and its row marker preservation.

    New records store every ancestor from the generation root to the direct
    parent. v2.0.0 records stored only the direct parent; both canonical forms
    are accepted, but the authoritative lineage is rebuilt from parent links
    AND each immutable quality plan's declared input/output paths. The
    returned ``chain`` is always the canonical cumulative chain.
    """

    provenance = input_entry.get("provenance") or {}
    parent_id = provenance.get("parent_input_id")
    if not parent_id:
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "衍生输入没有登记父数据与质量计划，无法纳入 provenance 链",
            details={"input_id": input_entry.get("id")},
        )
    lineage = resolve_input_lineage(state, input_entry)
    parent_entry = lineage[-2]
    expected_chain = [str(item["id"]) for item in lineage[:-1]]
    recorded_chain = [str(item) for item in (provenance.get("chain") or [])]
    if recorded_chain not in (expected_chain, [str(parent_id)]):
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "衍生输入的 provenance 父链既不是规范累积链，也不是旧版直接父表示",
            details={
                "input_id": input_entry.get("id"),
                "recorded_chain": recorded_chain,
                "expected_chain": expected_chain,
            },
        )
    plan_id = provenance.get("quality_plan_id")
    plan = next((item for item in state["plans"] if item["id"] == plan_id), None)
    if not plan or plan.get("type") != "quality":
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "衍生输入引用的质量计划未登记或类型不符：" + str(plan_id),
            details={"input_id": input_entry.get("id"), "quality_plan_id": plan_id},
        )
    if plan.get("status") != "confirmed":
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "衍生输入引用的质量计划不是已确认的不可变版本：" + str(plan_id),
            details={"input_id": input_entry.get("id"), "quality_plan_id": plan_id, "status": plan.get("status")},
        )
    declared_plan_hash = str(provenance.get("quality_plan_sha256") or "")
    if not declared_plan_hash or declared_plan_hash != plan.get("sha256"):
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "衍生输入记录的质量计划哈希与登记计划不一致",
            details={
                "input_id": input_entry.get("id"),
                "quality_plan_id": plan_id,
                "expected_sha256": plan.get("sha256"),
                "recorded_sha256": declared_plan_hash,
            },
        )
    if project_dir is None:
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "缺少项目目录，无法用不可变质量计划文档验证衍生边",
            details={"input_id": input_entry.get("id"), "quality_plan_id": plan_id},
        )
    project_root = Path(project_dir).resolve()
    plan_path = project_root / plan["path"]
    if not plan_path.is_file() or sha256_file(plan_path) != declared_plan_hash:
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "质量计划文件缺失或与登记的不可变哈希不一致",
            details={"input_id": input_entry.get("id"), "quality_plan_id": plan_id},
        )
    try:
        plan_document = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "质量计划文档无法读取为合法 JSON：" + str(exc),
            details={"input_id": input_entry.get("id"), "quality_plan_id": plan_id},
        ) from exc
    declared_input = str(plan_document.get("input") or "").replace("\\", "/")
    declared_output = str(plan_document.get("output") or "").replace("\\", "/")
    actual_parent_path = str(parent_entry.get("path") or "").replace("\\", "/")
    actual_child_path = str(input_entry.get("path") or "").replace("\\", "/")
    if declared_input != actual_parent_path or declared_output != actual_child_path:
        raise _bad_lineage(
            str(input_entry.get("path") or input_entry.get("id")),
            "不可变质量计划声明的 input/output 与登记父/子输入路径不一致",
            details={
                "input_id": input_entry.get("id"),
                "parent_input_id": parent_entry.get("id"),
                "quality_plan_id": plan_id,
                "declared_input": declared_input,
                "parent_path": actual_parent_path,
                "declared_output": declared_output,
                "child_path": actual_child_path,
            },
        )
    root_entry = lineage[0]
    root_provenance = root_entry.get("provenance") or {}
    if root_entry.get("origin") == "simulated":
        expected_plan_hash = str(root_provenance.get("simulation_plan_sha256") or "")
        if not expected_plan_hash:
            raise _bad_lineage(
                str(root_entry.get("path") or root_entry.get("id")),
                "模拟生成根缺少可核验的模拟计划哈希",
                details={"input_id": root_entry.get("id")},
            )
        for entry in lineage:
            prov = entry.get("provenance") or {}
            if entry.get("simulation_audit_id") != root_entry.get("simulation_audit_id"):
                raise _bad_lineage(
                    str(entry.get("path") or entry.get("id")),
                    "谱系成员绑定的模拟审计与生成根不一致",
                    details={
                        "input_id": entry.get("id"),
                        "audit_id": entry.get("simulation_audit_id"),
                        "root_audit_id": root_entry.get("simulation_audit_id"),
                    },
                )
            if str(prov.get("simulation_plan_sha256") or "") != expected_plan_hash:
                raise _bad_lineage(
                    str(entry.get("path") or entry.get("id")),
                    "谱系成员的模拟计划哈希与生成根不一致",
                    details={"input_id": entry.get("id")},
                )
    if parent_frame is not None and child_frame is not None:
        parent_columns = list(parent_frame.columns)
        child_columns = list(child_frame.columns)
        for column in MARKER_COLUMNS:
            if column in parent_columns and column not in child_columns:
                raise _conflict(
                    ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                    input_entry["path"],
                    "清洗删除了行级标记列：" + column,
                    [
                        "清洗计划不得删除或改写行级标记列",
                        "用 mrp quality 重新生成衍生数据集",
                    ],
                    details={
                        "input_id": input_entry["id"],
                        "missing_columns": [column],
                    },
                )
            if column in parent_columns and column in child_columns:
                parent_values = set(parent_frame[column].astype(str))
                child_values = set(child_frame[column].astype(str))
                if not child_values.issubset(parent_values):
                    raise _conflict(
                        ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                        input_entry["path"],
                        "清洗改写了行级标记列：" + column,
                        [
                            "清洗计划不得删除或改写行级标记列",
                            "用 mrp quality 重新生成衍生数据集",
                        ],
                        details={
                            "input_id": input_entry["id"],
                            "changed_columns": [column],
                        },
                    )
    return {
        "chain": expected_chain,
        "recorded_chain": recorded_chain,
        "legacy_direct_parent_chain": recorded_chain == [str(parent_id)] and recorded_chain != expected_chain,
        "parent_input_id": parent_id,
        "parent_path": actual_parent_path,
        "child_path": actual_child_path,
        "quality_plan_id": provenance.get("quality_plan_id"),
        "quality_plan_sha256": provenance.get("quality_plan_sha256"),
    }


def check_track_consistency(
    state: dict[str, Any],
    *,
    dataset_input_id: str,
    release_class: str | None,
    object_name: str,
) -> dict[str, Any]:
    """Check that the dataset and the release class belong to the same track.

    Design section 5.2 item 7: an evidence release may not use a simulated
    dataset, and the two tracks may never be merged into one plan.
    """

    entry = _find_input(state, dataset_input_id)
    if entry is None:
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            dataset_input_id,
            "当前分析轨引用的数据集未登记：" + dataset_input_id,
            ["用 mrp inspect 登记该数据集", "或用 mrp track set 切换到已登记的数据集"],
            details={"dataset_input_id": dataset_input_id},
        )
    origin = str(entry["origin"])
    expected_class = RELEASE_CLASS_BY_ORIGIN.get(origin)
    if expected_class is None:
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            entry["path"],
            "来源未知的输入不得进入分析轨：" + entry["id"],
            [
                "用 mrp inspect 重新登记并声明真实或模拟来源",
                "来源未知的文件不能成为分析轨数据集",
            ],
            details={"input_id": entry["id"], "origin": origin},
        )
    if release_class is not None and release_class != expected_class:
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            object_name,
            "当前发布类别为 "
            + release_class
            + "，但分析轨数据集来源为 "
            + origin
            + "（应属 "
            + expected_class
            + "）",
            [
                "把计划输入改为当前分析轨的数据集；或",
                "先把项目切到与该来源一致的数据轨并接受对应交付标记",
            ],
            details={
                "release_class": release_class,
                "dataset_origin": origin,
                "expected_release_class": expected_class,
                "input_id": entry["id"],
            },
        )
    return {
        "input_id": entry["id"],
        "origin": origin,
        "expected_release_class": expected_class,
        "release_class": release_class,
    }


def check_result_bindings(
    state: dict[str, Any],
    *,
    artifact_ids: list[str],
    release_class: str | None,
    object_name: str,
) -> list[dict[str, Any]]:
    """Check that the referenced result artifacts are current and on track.

    Design section 5.2 item 8: an invalidated or replaced artifact may not be
    used as the basis of a report.
    """

    bindings: list[dict[str, Any]] = []
    for artifact_id in artifact_ids:
        artifact = _find_artifact(state, artifact_id)
        if artifact is None:
            raise _conflict(
                ErrorCode.PROVENANCE_TRACK_CONFLICT,
                object_name,
                "引用的结果产物不存在：" + artifact_id,
                ["重新生成该结果产物"],
                details={"artifact_id": artifact_id},
            )
        if artifact["status"] not in ("succeeded", "partial"):
            raise _conflict(
                ErrorCode.PROVENANCE_TRACK_CONFLICT,
                object_name,
                "引用的结果产物状态为 " + str(artifact["status"]) + "：" + artifact_id,
                [
                    "按 mrp resume 给出的根因重跑该结果产物",
                    "失效产物不得作为报告依据",
                ],
                details={"artifact_id": artifact_id, "status": artifact["status"]},
            )
        provenance = artifact.get("provenance") or {}
        artifact_class = RELEASE_CLASS_BY_ORIGIN.get(str(provenance.get("origin") or ""))
        if release_class is not None and artifact_class is not None:
            if artifact_class != release_class:
                raise _conflict(
                    ErrorCode.PROVENANCE_TRACK_CONFLICT,
                    object_name,
                    "引用的结果产物属于 "
                    + artifact_class
                    + " 轨，与当前发布类别 "
                    + release_class
                    + " 不一致：" + artifact_id,
                    [
                        "换用当前分析轨的结果产物",
                        "或把项目切到该结果产物所属的数据轨",
                    ],
                    details={
                        "artifact_id": artifact_id,
                        "artifact_release_class": artifact_class,
                        "release_class": release_class,
                    },
                )
        bindings.append(
            {
                "artifact_id": artifact_id,
                "kind": artifact["kind"],
                "status": artifact["status"],
                "release_class": artifact_class,
            }
        )
    return bindings


def resolve_dataset(
    state: dict[str, Any],
    *,
    dataset_input_id: str | None = None,
    relative_path: str | None = None,
    require_current_track: bool = True,
) -> dict[str, Any]:
    """Resolve the dataset a plan refers to into a registered input.

    Design section 5.2 item 1: the reference must be a registered input, and
    it must be the current analysis track dataset or a derivative on its
    provenance chain.
    """

    analysis = state["tracks"].get("analysis") or {}
    chain = list(analysis.get("provenance_chain") or [])
    current_id = analysis.get("dataset_input_id")

    if dataset_input_id is None and relative_path is not None:
        for entry in state["inputs"]:
            if entry["path"] == relative_path:
                dataset_input_id = entry["id"]
                break
    if dataset_input_id is None:
        dataset_input_id = current_id
    if dataset_input_id is None:
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            str(relative_path or "plan input"),
            "计划引用的输入没有登记，且项目尚未设置当前分析轨",
            [
                "用 mrp inspect --dir <project> --input <file> --origin real 登记输入",
                "用 mrp track set --dir <project> --track analysis --dataset <IN-id> 设置分析轨",
            ],
            details={"relative_path": relative_path},
        )
    entry = _find_input(state, dataset_input_id)
    if entry is None:
        raise _conflict(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            dataset_input_id,
            "计划引用的数据集未登记：" + dataset_input_id,
            ["用 mrp inspect 登记该数据集"],
            details={"dataset_input_id": dataset_input_id},
        )
    if current_id is not None and require_current_track:
        allowed = {current_id, *chain}
        if dataset_input_id not in allowed:
            raise _conflict(
                ErrorCode.PROVENANCE_TRACK_CONFLICT,
                entry["path"],
                "计划输入 "
                + dataset_input_id
                + " 不在当前分析轨数据集 "
                + str(current_id)
                + " 的 provenance 链上",
                [
                    "把计划输入改为当前分析轨数据集或其衍生数据集；或",
                    "先用 mrp track set 切换当前分析轨",
                ],
                details={
                    "dataset_input_id": dataset_input_id,
                    "current_analysis_input_id": current_id,
                    "provenance_chain": chain,
                },
            )
    return entry


def _expected_plan_hash(state: dict[str, Any], entry: dict[str, Any]) -> str | None:
    """Return the simulation plan hash the dataset rows are expected to carry."""

    provenance = entry.get("provenance") or {}
    declared = provenance.get("simulation_plan_sha256")
    if declared:
        return str(declared)
    plan_id = provenance.get("simulation_plan_id")
    if plan_id:
        plan = next((item for item in state["plans"] if item["id"] == plan_id), None)
        if plan is not None:
            return str(plan["sha256"])
    return None


def verify_dataset(
    state: dict[str, Any],
    project_dir: Path,
    *,
    dataset_input_id: str | None = None,
    relative_path: str | None = None,
    release_class: str | None = None,
    require_row_markers: bool = True,
    require_current_track: bool = True,
    object_name: str | None = None,
) -> ProvenanceReport:
    """Run the full cross check on one dataset and return the report.

    This is the entry point every executing command calls in the validate
    phase. It raises the structured error of the first failed check, so a
    conflict never reaches the write phase.
    """

    root = Path(project_dir).resolve()
    entry = resolve_dataset(
        state,
        dataset_input_id=dataset_input_id,
        relative_path=relative_path,
        require_current_track=require_current_track,
    )
    name = object_name or entry["path"]
    lineage = resolve_input_lineage(state, entry)
    lineage_ids = [str(item["id"]) for item in lineage]

    problems = verify_input_hashes(state, root, lineage_ids)
    if problems:
        problem = problems[0]
        raise _conflict(
            ErrorCode.HASH_MISMATCH,
            entry["path"],
            "输入文件哈希与登记值不一致（"
            + str(problem.get("problem"))
            + "），拒绝静默重新登记",
            [
                "从备份恢复该输入文件；或",
                "重新登记一份新的输入（新的 id 与新的哈希）",
            ],
            details={"problems": problems},
        )

    consistency = check_track_consistency(
        state,
        dataset_input_id=entry["id"],
        release_class=release_class,
        object_name=name,
    )

    origin = str(entry["origin"])
    frames = {str(item["id"]): _read_frame(root / item["path"]) for item in lineage}
    frame = frames[str(entry["id"])]
    marker_details: dict[str, Any] = {}
    if require_row_markers:
        expected_plan_hash = None
        if origin == "simulated":
            expected_plan_hash = _expected_plan_hash(state, entry)
            root_entry = lineage[0]
            if not expected_plan_hash:
                expected_plan_hash = (root_entry.get("provenance") or {}).get("simulation_plan_sha256")
        marker_details = check_row_markers(
            frame,
            origin=origin,
            object_name=name,
            expected_plan_sha256=expected_plan_hash,
        )

    audit_details: dict[str, Any] = {}
    if origin == "simulated":
        audit_details = audit_simulation_chain(state, root, input_entry=entry)

    quality_details: dict[str, Any] = {}
    quality_edges: list[dict[str, Any]] = []
    if len(lineage) > 1:
        for parent_entry, child_entry in zip(lineage, lineage[1:], strict=False):
            edge = check_quality_chain(
                state,
                input_entry=child_entry,
                parent_frame=frames[str(parent_entry["id"])],
                child_frame=frames[str(child_entry["id"])],
                project_dir=root,
            )
            quality_edges.append({"child_input_id": child_entry["id"], **edge})
        quality_details = quality_edges[-1]

    analysis = state["tracks"].get("analysis") or {}
    report = ProvenanceReport(
        dataset_input_id=entry["id"],
        origin=origin,
        track="real" if origin == "real" else "simulated",
        release_class=consistency["expected_release_class"],
        provenance_chain=lineage_ids[:-1],
        simulation_audit_id=audit_details.get("audit_id"),
        row_marker_verified=bool(marker_details.get("row_marker_verified")),
        checks=[
            "input_registration",
            "hash_consistency",
            "row_markers",
            "registered_origin",
            "simulation_audit",
            "quality_chain",
            "track_consistency",
        ],
        details={
            "markers": marker_details,
            "audit": audit_details,
            "quality": quality_details,
            "quality_edges": quality_edges,
            "lineage": lineage_ids,
            "root_input_id": lineage_ids[0],
            "current_analysis_input_id": analysis.get("dataset_input_id"),
            "release_class": release_class,
        },
    )
    return report
