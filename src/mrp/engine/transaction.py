"""Transactional write engine for the v2 project (design section 3.5).

Every write command follows the same sequence:

1. validate everything first (state, schema, semantics, path protection);
2. stage all new files and backups under .mrp/tx/<txid>/;
3. write a journal describing the operations;
4. replace the target files;
5. commit by atomically replacing project.json, the single commit point;
6. clean the staging area.

A failure before step 5 leaves the previous state and the previous files intact.
A crash after step 5 is detected on the next load: the journal is compared
with the state, and the transaction is either finished (cleanup only) or rolled
back from the backups.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import canonical_sha256, sha256_bytes, sha256_file
from mrp.engine import events
from mrp.engine import paths as path_guard
from mrp.engine.schemas import validate_document
from mrp.engine.state import STATE_SCHEMA, state_path, utc_now

JOURNAL_NAME = "journal.json"
STAGE_DIR = "staged"
BACKUP_DIR = "backups"
COMMITTED_MARKER = "committed"


@dataclass(frozen=True)
class FileOp:
    """One staged file operation."""

    target: str
    content: bytes | None = None
    source: Path | None = None


@dataclass
class Transaction:
    """A staged set of operations plus the next state."""

    project_dir: Path
    txid: str
    ops: list[FileOp] = field(default_factory=list)
    next_state: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def tx_dir(self) -> Path:
        return self.project_dir.resolve() / ".mrp" / "tx" / self.txid

    @property
    def stage_dir(self) -> Path:
        return self.tx_dir / STAGE_DIR

    @property
    def backup_dir(self) -> Path:
        return self.tx_dir / BACKUP_DIR

    @property
    def journal_path(self) -> Path:
        return self.tx_dir / JOURNAL_NAME


_JOURNAL_SCHEMA = "2.0"
_TXID_RE = re.compile(r"^[0-9a-f]{16}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_RESERVED_TARGET_ROOTS = frozenset({".git", ".mrp"})
_RESERVED_TARGETS = frozenset({"project.json"})


@dataclass(frozen=True)
class _RollbackItem:
    target: str
    backup: bytes | None
    staged: bytes | None


@dataclass(frozen=True)
class _RecoveryPlan:
    txid: str
    tx_dir: Path
    action: str
    items: tuple[_RollbackItem, ...] = ()
    command: Any = None


def _recovery_refusal(
    code: ErrorCode,
    txid: str | None,
    reason: str,
    *,
    details: dict[str, Any] | None = None,
) -> MrpError:
    return MrpError(
        code,
        object=".mrp/tx/" + str(txid or ""),
        reason=reason,
        fix=[
            "保留项目与事务目录现场，先向可信来源核对项目及日志完整性",
            "不要手工放行、覆盖日志或复制来路不明的备份；从可信备份恢复",
        ],
        details=details,
    )


def _has_reparse_flag(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG)


def _is_link_or_reparse(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or _has_reparse_flag(info)


def _lstat_entry(path: Path, txid: str, label: str) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _recovery_refusal(
            ErrorCode.STATE_CONFLICT,
            txid,
            f"无法安全检查{label}：{exc}",
            details={"path": str(path)},
        ) from exc


def _assert_no_reparse_components(
    path: Path,
    anchor: Path,
    txid: str | None,
    label: str,
) -> None:
    """Reject links and Windows reparse points on every component below anchor."""

    try:
        relative = path.relative_to(anchor)
    except ValueError as exc:
        raise _recovery_refusal(
            ErrorCode.PATH_FORBIDDEN,
            txid,
            f"{label}不在允许的目录内",
            details={"path": str(path)},
        ) from exc
    current = anchor
    parts = relative.parts
    for index, part in enumerate(parts):
        current = current / part
        info = _lstat_entry(current, txid or "", label)
        if info is None:
            break
        if _is_link_or_reparse(info):
            raise _recovery_refusal(
                ErrorCode.PATH_FORBIDDEN,
                txid,
                f"{label}经过符号链接或重解析点，拒绝恢复",
                details={"path": str(current)},
            )
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise _recovery_refusal(
                ErrorCode.STATE_CONFLICT,
                txid,
                f"{label}的父路径不是目录，拒绝恢复",
                details={"path": str(current)},
            )


def _validated_target_parts(target: Any, txid: str, label: str) -> tuple[str, ...]:
    if not isinstance(target, str) or not target:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, f"{label}缺失或不是字符串")
    if (
        target != target.strip()
        or "\\" in target
        or ":" in target
        or any(ord(char) < 32 or ord(char) == 127 for char in target)
    ):
        raise _recovery_refusal(
            ErrorCode.PATH_FORBIDDEN,
            txid,
            f"{label}不是规范的 POSIX 相对路径，拒绝恢复",
            details={"target": target},
        )
    posix = PurePosixPath(target)
    windows = PureWindowsPath(target)
    parts = posix.parts
    if (
        posix.is_absolute()
        or windows.root
        or windows.drive
        or windows.is_absolute()
        or posix.as_posix() != target
        or not parts
        or any(part in {".", ".."} or part.endswith((" ", ".")) for part in parts)
    ):
        raise _recovery_refusal(
            ErrorCode.PATH_FORBIDDEN,
            txid,
            f"{label}不是规范的相对路径，拒绝恢复",
            details={"target": target},
        )
    if target in _RESERVED_TARGETS or parts[0] in _RESERVED_TARGET_ROOTS:
        raise _recovery_refusal(
            ErrorCode.PATH_FORBIDDEN,
            txid,
            f"{label}指向受保护的项目控制文件，拒绝恢复",
            details={"target": target},
        )
    return parts


def _read_regular_bytes(
    path: Path,
    txid: str,
    label: str,
    *,
    missing_code: ErrorCode = ErrorCode.HASH_MISMATCH,
) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError as exc:
        raise _recovery_refusal(missing_code, txid, f"{label}不存在，拒绝恢复") from exc
    except OSError as exc:
        raise _recovery_refusal(
            ErrorCode.STATE_CONFLICT,
            txid,
            f"无法安全读取{label}：{exc}",
            details={"path": str(path)},
        ) from exc
    try:
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if _is_link_or_reparse(info) or not stat.S_ISREG(info.st_mode):
                raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, txid, f"{label}不是普通文件")
            return handle.read()
    except MrpError:
        raise
    except OSError as exc:
        raise _recovery_refusal(
            ErrorCode.STATE_CONFLICT,
            txid,
            f"读取{label}失败：{exc}",
            details={"path": str(path)},
        ) from exc


def _valid_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(_DIGEST_RE.fullmatch(value))


def _require_fields(op: Any, txid: str, label: str) -> dict[str, Any]:
    if not isinstance(op, dict):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, f"{label}不是对象")
    target = op.get("target")
    if not isinstance(target, str) or not target:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, f"{label}缺少 target")
    if not _valid_digest(op.get("sha256")):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, f"{label}的 sha256 无效")
    if not isinstance(op.get("bytes"), int) or isinstance(op.get("bytes"), bool) or op["bytes"] < 0:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, f"{label}的 bytes 无效")
    backup_sha256 = op.get("backup_sha256")
    if backup_sha256 is not None and not _valid_digest(backup_sha256):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, f"{label}的 backup_sha256 无效")
    return op


def _assert_clean_tx_tree(tx_dir: Path, root: Path, txid: str) -> None:
    _assert_no_reparse_components(tx_dir, root, txid, "事务目录")
    info = _lstat_entry(tx_dir, txid, "事务目录")
    if info is None or not stat.S_ISDIR(info.st_mode):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务目录不存在或不是目录")
    resolved_root = root.resolve()
    if tx_dir.resolve(strict=False) == resolved_root or not tx_dir.resolve(strict=False).is_relative_to(
        resolved_root / ".mrp" / "tx"
    ):
        raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, txid, "事务目录不在当前项目的 .mrp/tx 下")
    stack = [tx_dir]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                paths = [Path(entry.path) for entry in entries]
        except OSError as exc:
            raise _recovery_refusal(
                ErrorCode.STATE_CONFLICT, txid, f"无法检查事务目录内容：{exc}"
            ) from exc
        for entry_path in paths:
            entry_info = _lstat_entry(entry_path, txid, "事务目录内容")
            if entry_info is None:
                continue
            if _is_link_or_reparse(entry_info):
                raise _recovery_refusal(
                    ErrorCode.PATH_FORBIDDEN,
                    txid,
                    "事务目录内含符号链接或重解析点，拒绝清理或恢复",
                    details={"path": str(entry_path)},
                )
            if stat.S_ISDIR(entry_info.st_mode):
                stack.append(entry_path)


def _validate_backup_asset(
    tx_dir: Path,
    root: Path,
    txid: str,
    target: str,
    parts: tuple[str, ...],
    expected: str | None,
    *,
    require_backup: bool,
) -> bytes | None:
    backup_root = tx_dir / BACKUP_DIR
    backup = backup_root.joinpath(*parts)
    _assert_no_reparse_components(backup, root, txid, "事务备份")
    canonical_root = backup_root.resolve(strict=False)
    canonical_backup = backup.resolve(strict=False)
    if not canonical_backup.is_relative_to(canonical_root) or canonical_backup == canonical_root:
        raise _recovery_refusal(
            ErrorCode.PATH_FORBIDDEN, txid, "备份路径越出本事务的 backups 目录，拒绝恢复"
        )
    info = _lstat_entry(backup, txid, "事务备份")
    if info is None:
        if require_backup and expected is not None:
            raise _recovery_refusal(
                ErrorCode.HASH_MISMATCH, txid, "事务备份缺失，无法验证恢复来源", details={"target": target}
            )
        return None
    if not stat.S_ISREG(info.st_mode):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务备份不是普通文件")
    if expected is None:
        raise _recovery_refusal(
            ErrorCode.HASH_MISMATCH, txid, "日志声称无备份但备份文件存在，拒绝恢复"
        )
    data = _read_regular_bytes(backup, txid, "事务备份")
    actual = canonical_sha256({"sha256": sha256_bytes(data)})
    if actual != expected:
        raise _recovery_refusal(
            ErrorCode.HASH_MISMATCH,
            txid,
            "事务备份摘要与日志不符，拒绝恢复",
            details={"target": target},
        )
    return data


def _validate_rollback_item(
    root: Path,
    tx_dir: Path,
    txid: str,
    op: dict[str, Any],
    label: str,
) -> _RollbackItem:
    target = op["target"]
    parts = _validated_target_parts(target, txid, label + ".target")
    absolute = root.joinpath(*parts)
    _assert_no_reparse_components(absolute, root, txid, label + ".target")
    canonical = absolute.resolve(strict=False)
    if canonical == root or not canonical.is_relative_to(root):
        raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, txid, "恢复目标越出项目目录")
    target_info = _lstat_entry(absolute, txid, label + ".target")
    if target_info is not None and (
        _is_link_or_reparse(target_info) or not stat.S_ISREG(target_info.st_mode)
    ):
        raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, txid, "恢复目标不是普通文件或经过重解析点")

    staged = tx_dir / STAGE_DIR / target
    _assert_no_reparse_components(staged, root, txid, "事务暂存文件")
    staged_info = _lstat_entry(staged, txid, "事务暂存文件")
    if staged_info is None or not stat.S_ISREG(staged_info.st_mode):
        raise _recovery_refusal(ErrorCode.HASH_MISMATCH, txid, "事务暂存文件缺失或不是普通文件")
    staged_data = _read_regular_bytes(staged, txid, "事务暂存文件")
    if len(staged_data) != op["bytes"] or sha256_bytes(staged_data) != op["sha256"]:
        raise _recovery_refusal(ErrorCode.HASH_MISMATCH, txid, "事务暂存文件摘要或长度与日志不符")

    backup_data = _validate_backup_asset(
        tx_dir, root, txid, target, parts, op.get("backup_sha256"), require_backup=True
    )
    if backup_data is None and target_info is not None:
        # A newly created target must be absent or a prefix of the staged bytes;
        # anything else means another writer changed the path after the crash.
        current = _read_regular_bytes(absolute, txid, "待回滚的新文件")
        if len(current) > len(staged_data) or not staged_data.startswith(current):
            raise _recovery_refusal(
                ErrorCode.HASH_MISMATCH,
                txid,
                "无备份的新建目标已偏离本事务暂存内容，拒绝删除",
                details={"target": target},
            )
    return _RollbackItem(
        target=target,
        backup=backup_data,
        staged=staged_data if backup_data is None else None,
    )


def _journal_phase_and_targets(root: Path, directory: Path) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    txid = directory.name
    if not _TXID_RE.fullmatch(txid):
        raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, txid, "事务目录名不是合法的事务标识")
    journal_bytes = _read_regular_bytes(
        directory / JOURNAL_NAME, txid, "事务日志", missing_code=ErrorCode.FILE_NOT_FOUND
    )
    try:
        journal = json.loads(journal_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _recovery_refusal(ErrorCode.INVALID_JSON, txid, "事务日志不是有效的 UTF-8 JSON") from exc
    if not isinstance(journal, dict):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志不是对象")
    if journal.get("schema_version") != _JOURNAL_SCHEMA:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志 schema_version 不兼容")
    if journal.get("txid") != txid:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志 txid 与所在目录不一致")
    phase = journal.get("phase")
    if phase not in {"prepared", "committed"}:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志 phase 无效")
    if not isinstance(journal.get("ops"), list):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志缺少 ops 列表")
    if "next_state_sha256" not in journal:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志缺少 next_state_sha256")
    expected_next = journal.get("next_state_sha256")
    if expected_next is not None and not _valid_digest(expected_next):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志 next_state_sha256 无效")
    metadata = journal.get("metadata", {})
    if metadata is not None and not isinstance(metadata, dict):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志 metadata 无效")
    event_op = journal.get("event_op")
    if event_op is not None and not isinstance(event_op, dict):
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, txid, "事务日志 event_op 无效")
    operations = list(journal["ops"])
    if event_op is not None:
        operations.append(event_op)
    return journal, phase, operations


def _build_recovery_plans(root: Path) -> list[_RecoveryPlan]:
    tx_root = root / ".mrp" / "tx"
    _assert_no_reparse_components(tx_root, root, None, "事务根目录")
    root_info = _lstat_entry(tx_root, "", "事务根目录")
    if root_info is None or not stat.S_ISDIR(root_info.st_mode):
        return []
    try:
        directories = sorted(tx_root.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise _recovery_refusal(ErrorCode.STATE_CONFLICT, None, f"无法枚举事务目录：{exc}") from exc
    pending: list[tuple[Path, dict[str, Any], str, list[dict[str, Any]]]] = []
    for directory in directories:
        dir_info = _lstat_entry(directory, "", "事务目录")
        if dir_info is None:
            continue
        if _is_link_or_reparse(dir_info):
            raise _recovery_refusal(
                ErrorCode.PATH_FORBIDDEN,
                directory.name,
                "事务根目录内含符号链接或重解析点，拒绝恢复",
            )
        if not stat.S_ISDIR(dir_info.st_mode):
            continue
        journal_path = directory / JOURNAL_NAME
        journal_info = _lstat_entry(journal_path, directory.name, "事务日志")
        if journal_info is None:
            continue
        if _is_link_or_reparse(journal_info) or not stat.S_ISREG(journal_info.st_mode):
            raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, directory.name, "事务日志不是普通文件")
        _assert_clean_tx_tree(directory, root, directory.name)
        journal, phase, operations = _journal_phase_and_targets(root, directory)
        pending.append((directory, journal, phase, operations))

    plans: list[_RecoveryPlan] = []
    for directory, journal, phase, operations in pending:
        txid = directory.name
        seen: set[str] = set()
        committed = phase == "committed"
        expected_next = journal.get("next_state_sha256")
        if not committed and expected_next:
            current = state_path(root)
            if current.is_file():
                try:
                    document = json.loads(current.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    document = None
                if isinstance(document, dict) and canonical_sha256(document) == expected_next:
                    committed = True
        if committed:
            for index, raw_op in enumerate(operations):
                op = _require_fields(raw_op, txid, f"ops[{index}]")
                parts = _validated_target_parts(op["target"], txid, f"ops[{index}].target")
                absolute = root.joinpath(*parts)
                _assert_no_reparse_components(absolute, root, txid, f"ops[{index}].target")
                if not absolute.resolve(strict=False).is_relative_to(root):
                    raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, txid, "日志目标越出项目目录")
                _validate_backup_asset(
                    directory,
                    root,
                    txid,
                    op["target"],
                    parts,
                    op.get("backup_sha256"),
                    require_backup=False,
                )
            plans.append(_RecoveryPlan(txid=txid, tx_dir=directory, action="cleanup"))
            continue
        items: list[_RollbackItem] = []
        for index, raw_op in enumerate(operations):
            op = _require_fields(raw_op, txid, f"ops[{index}]")
            item = _validate_rollback_item(root, directory, txid, op, f"ops[{index}]")
            normalized = os.path.normcase(str(root.joinpath(*PurePosixPath(item.target).parts)))
            if normalized in seen:
                raise _recovery_refusal(
                    ErrorCode.STATE_CONFLICT, txid, "事务日志对同一目标重复登记，拒绝恢复"
                )
            seen.add(normalized)
            items.append(item)
        metadata = journal.get("metadata") or {}
        plans.append(
            _RecoveryPlan(
                txid=txid,
                tx_dir=directory,
                action="rollback",
                items=tuple(items),
                command=metadata.get("command"),
            )
        )
    return plans


def _apply_recovery_plan(root: Path, plan: _RecoveryPlan) -> dict[str, Any]:
    _assert_clean_tx_tree(plan.tx_dir, root, plan.txid)
    if plan.action == "cleanup":
        shutil.rmtree(plan.tx_dir, ignore_errors=True)
        return {"txid": plan.txid, "action": "cleanup", "detail": "已提交事务的残留清理"}
    restored: list[str] = []
    for item in plan.items:
        parts = PurePosixPath(item.target).parts
        target = root.joinpath(*parts)
        _assert_no_reparse_components(target, root, plan.txid, "恢复目标")
        if not target.resolve(strict=False).is_relative_to(root):
            raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, plan.txid, "恢复目标越出项目目录")
        target_info = _lstat_entry(target, plan.txid, "恢复目标")
        if target_info is not None and (
            _is_link_or_reparse(target_info) or not stat.S_ISREG(target_info.st_mode)
        ):
            raise _recovery_refusal(ErrorCode.PATH_FORBIDDEN, plan.txid, "恢复目标不是普通文件或经过重解析点")
        if item.backup is not None:
            path_guard.write_bytes_atomic(target, item.backup)
            restored.append(item.target)
        elif target_info is not None:
            assert item.staged is not None
            current = _read_regular_bytes(target, plan.txid, "待回滚的新文件")
            if len(current) > len(item.staged) or not item.staged.startswith(current):
                raise _recovery_refusal(
                    ErrorCode.HASH_MISMATCH, plan.txid, "无备份的新建目标已偏离本事务暂存内容，拒绝删除"
                )
            _assert_no_reparse_components(target, root, plan.txid, "恢复目标")
            os.unlink(target)
            restored.append(item.target)
    _assert_clean_tx_tree(plan.tx_dir, root, plan.txid)
    shutil.rmtree(plan.tx_dir, ignore_errors=True)
    return {
        "txid": plan.txid,
        "action": "rollback",
        "detail": "回滚未提交事务并清理 staging",
        "restored": restored,
        "command": plan.command,
    }


def new_transaction(project_dir: Path, metadata: dict[str, Any] | None = None) -> Transaction:
    """Create a transaction with a fresh transaction identifier."""

    root = Path(project_dir).resolve()
    return Transaction(
        project_dir=root,
        txid=uuid.uuid4().hex[:16],
        metadata=dict(metadata or {}),
    )


def _relative(project_dir: Path, path: Path) -> str:
    root = Path(project_dir).resolve()
    target = Path(path).resolve()
    try:
        return target.relative_to(root).as_posix()
    except ValueError as exc:
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=str(target),
            reason="事务操作的目标路径不在项目目录内：" + str(target),
            fix=["只把项目目录内的文件加入事务"],
        ) from exc


def protected_paths(project_dir: Path, state: dict[str, Any]) -> list[Path]:
    """Return every registered file that an output may not overwrite."""

    root = Path(project_dir).resolve()
    protected: list[Path] = []
    for entry in state["inputs"]:
        protected.append(root / entry["path"])
    for entry in state["plans"]:
        if entry["status"] == "confirmed":
            protected.append(root / entry["path"])
    for entry in state["artifacts"]:
        protected.append(root / entry["path"])
    return protected


def assert_operation_allowed(
    project_dir: Path,
    state: dict[str, Any],
    target: str,
    *,
    allow_deliverable_replace: bool = False,
) -> None:
    """Apply the path protection rules to one transaction target."""

    root = Path(project_dir).resolve()
    absolute = root / target
    context = "事务写入"
    path_guard.assert_no_dangerous_relative(target, context)
    path_guard.assert_inside_project(absolute, root, context)
    path_guard.assert_no_symlink_escape(absolute, root, context)
    protected = protected_paths(root, state)
    path_guard.assert_not_overlapping(absolute, protected, context)
    if not allow_deliverable_replace:
        path_guard.assert_output_not_overwriting(absolute, protected, context)


def _write_staged(stage_dir: Path, target: str, data: bytes) -> Path:
    staged = stage_dir / target
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(data)
    return staged


def _journal_payload(transaction: Transaction, staged: Sequence[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "txid": transaction.txid,
        "created_at": utc_now(),
        "phase": "prepared",
        "project_dir": str(transaction.project_dir),
        "metadata": transaction.metadata,
        "ops": list(staged),
        "next_state_sha256": (
            canonical_sha256(transaction.next_state) if transaction.next_state is not None else None
        ),
    }


def _write_journal(transaction: Transaction, payload: dict[str, Any]) -> None:
    transaction.journal_path.parent.mkdir(parents=True, exist_ok=True)
    transaction.journal_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + chr(10),
        encoding="utf-8",
        newline=chr(10),
    )


def _backup_existing(transaction: Transaction, target: str) -> str | None:
    absolute = transaction.project_dir / target
    if not absolute.exists():
        return None
    backup = transaction.backup_dir / target
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(absolute, backup)
    return canonical_sha256({"sha256": sha256_file(backup)})


def _apply_op(transaction: Transaction, op: dict[str, Any]) -> None:
    target = transaction.project_dir / op["target"]
    staged = transaction.stage_dir / op["target"]
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(staged, target)


def _restore_backup(transaction: Transaction, op: dict[str, Any]) -> None:
    backup = transaction.backup_dir / op["target"]
    target = transaction.project_dir / op["target"]
    if not backup.exists():
        if target.exists():
            target.unlink()
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup, target)


def prepare(
    transaction: Transaction,
    state: dict[str, Any],
    *,
    allow_deliverable_replace: Iterable[str] = (),
    validate: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Stage every operation and write the journal.

    The caller has already validated the state. This function performs the
    path protection checks, writes the staged files and the backups, and
    records the journal. Nothing outside .mrp/tx/<txid>/ is touched.
    """

    allowed = set(allow_deliverable_replace)
    try:
        return _prepare(
            transaction,
            state,
            allowed=allowed,
            validate=validate,
        )
    except Exception:
        abort(transaction)
        raise


def _prepare(
    transaction: Transaction,
    state: dict[str, Any],
    *,
    allowed: set[str],
    validate: Callable[[dict[str, Any]], None] | None,
) -> dict[str, Any]:
    """Write the staged files, the backups and the journal."""

    transaction.stage_dir.mkdir(parents=True, exist_ok=True)
    transaction.backup_dir.mkdir(parents=True, exist_ok=True)
    staged_ops: list[dict[str, Any]] = []
    for op in transaction.ops:
        target = op.target
        assert_operation_allowed(
            transaction.project_dir,
            state,
            target,
            allow_deliverable_replace=target in allowed,
        )
        if op.content is not None and op.source is not None:
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=target,
                reason="事务操作不能同时提供内容与源文件：" + target,
                fix=["只提供 content 或 source 其中之一"],
            )
        if op.content is None and op.source is None:
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=target,
                reason="事务操作缺少内容：" + target,
                fix=["为该操作提供 content 或 source"],
            )
        if op.source is not None:
            source = Path(op.source)
            if not source.is_file():
                raise MrpError(
                    ErrorCode.FILE_NOT_FOUND,
                    object=str(source),
                    reason="事务操作的源文件不存在：" + str(source),
                    fix=["先生成该文件再重试"],
                )
            data = source.read_bytes()
        else:
            data = op.content or b""
        staged_path = _write_staged(transaction.stage_dir, target, data)
        backup_digest = _backup_existing(transaction, target)
        staged_ops.append(
            {
                "target": target,
                "staged": str(staged_path),
                "sha256": sha256_bytes(data),
                "bytes": len(data),
                "backup_sha256": backup_digest,
            }
        )
    event_op: dict[str, Any] | None = None
    if transaction.next_state is not None:
        event_op = _stage_event_op(transaction, state, validate)
    payload = _journal_payload(transaction, staged_ops)
    if event_op is not None:
        payload["event_op"] = event_op
    _write_journal(transaction, payload)
    return payload


def _stage_event_op(
    transaction: Transaction,
    state: dict[str, Any],
    validate: Callable[[dict[str, Any]], None] | None,
) -> dict[str, Any]:
    """Stage the next event-log line inside the transaction (design 3.5 step 8)."""

    root = transaction.project_dir.resolve()
    relative = str(state["events"]["log"])
    path_guard.assert_no_dangerous_relative(relative, "事务事件日志")
    path_guard.assert_inside_project(root / relative, root, "事务事件日志")
    path_guard.assert_no_symlink_escape(root / relative, root, "事务事件日志")
    metadata = dict(transaction.metadata or {})
    command = str(metadata.pop("command", "") or "unknown")
    assert transaction.next_state is not None
    event = events.transaction_event(
        txid=transaction.txid,
        command=command,
        revision=transaction.next_state.get("revision"),
        metadata=metadata,
    )
    sequence, data = events.staged_log_bytes(root, relative, state, event)
    assert transaction.next_state is not None
    transaction.next_state["events"] = {
        **transaction.next_state["events"],
        "last_seq": sequence,
    }
    validate_document(transaction.next_state, STATE_SCHEMA)
    if validate is not None:
        validate(transaction.next_state)
    staged_path = _write_staged(transaction.stage_dir, relative, data)
    backup_digest = _backup_existing(transaction, relative)
    return {
        "target": relative,
        "staged": str(staged_path),
        "sha256": sha256_bytes(data),
        "bytes": len(data),
        "backup_sha256": backup_digest,
        "seq": sequence,
    }


def commit(transaction: Transaction) -> dict[str, Any]:
    """Apply the staged operations and commit the new state.

    The state file is replaced atomically and is the single commit point. A
    crash before that replacement leaves the old state in place; the journal
    lets the next load roll the file operations back.
    """

    if not transaction.journal_path.is_file():
        raise MrpError(
            ErrorCode.INTERNAL_ERROR,
            object=str(transaction.journal_path),
            reason="事务缺少日志文件，无法提交",
            fix=["放弃该事务并重新执行命令"],
        )
    journal = json.loads(transaction.journal_path.read_text(encoding="utf-8"))
    applied: list[str] = []
    try:
        pending_ops = list(journal["ops"])
        if journal.get("event_op"):
            pending_ops.append(journal["event_op"])
        for op in pending_ops:
            # 先登记再写：替换可能已部分/完全落地后才抛错（如日志替换后的异常），
            # 回滚必须也恢复该目标，不能只恢复“调用正常返回”的文件。
            applied.append(op["target"])
            _apply_op(transaction, op)
        if transaction.next_state is not None:
            state_target = transaction.project_dir / "project.json"
            state_target.parent.mkdir(parents=True, exist_ok=True)
            payload = (
                json.dumps(
                    transaction.next_state,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=False,
                )
                + chr(10)
            )
            temporary = state_target.with_name("." + state_target.name + ".commit-tmp")
            temporary.write_text(payload, encoding="utf-8", newline=chr(10))
            temporary.replace(state_target)
    except Exception:
        for target in reversed(applied):
            _restore_backup(transaction, {"target": target})
        abort(transaction)
        raise
    journal["phase"] = "committed"
    journal["committed_at"] = utc_now()
    _write_journal(transaction, journal)
    (transaction.tx_dir / COMMITTED_MARKER).write_text(
        journal["committed_at"] + chr(10), encoding="utf-8", newline=chr(10)
    )
    cleanup(transaction)
    return {
        "txid": transaction.txid,
        "committed_at": journal["committed_at"],
        "applied": applied,
        "state_revision": (
            transaction.next_state.get("revision") if transaction.next_state is not None else None
        ),
    }


def abort(transaction: Transaction) -> None:
    """Remove the staging area of a transaction that failed before commit."""

    if transaction.tx_dir.exists():
        shutil.rmtree(transaction.tx_dir, ignore_errors=True)


def cleanup(transaction: Transaction) -> None:
    """Remove the staging area and backups of a committed transaction."""

    if transaction.tx_dir.exists():
        shutil.rmtree(transaction.tx_dir, ignore_errors=True)


def pending_transactions(project_dir: Path) -> list[dict[str, Any]]:
    """Return the journals of transactions that did not finish."""

    tx_root = Path(project_dir).resolve() / ".mrp" / "tx"
    pending: list[dict[str, Any]] = []
    if not tx_root.is_dir():
        return pending
    for directory in sorted(tx_root.iterdir(), key=lambda item: item.name):
        if not directory.is_dir():
            continue
        journal_path = directory / JOURNAL_NAME
        if not journal_path.is_file():
            continue
        try:
            journal = json.loads(journal_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            journal = {"txid": directory.name, "phase": "unreadable"}
        journal["txid"] = journal.get("txid", directory.name)
        journal["tx_dir"] = str(directory)
        pending.append(journal)
    return pending


def recover(project_dir: Path) -> list[dict[str, Any]]:
    """Recover pending transactions only after validating every journal asset.

    A transaction whose next state is already on disk is treated as committed
    and only its staging area is removed. Otherwise the replaced files are
    restored from the backups (including the event-log line the transaction
    staged) and the transaction directory is deleted. Every recovery action is
    returned so the caller can write it to the event log.
    """

    root = Path(project_dir).resolve()
    plans = _build_recovery_plans(root)
    return [_apply_recovery_plan(root, plan) for plan in plans]


class TransactionError(MrpError):
    """Raised when a transaction cannot be prepared or committed."""


def run_transaction(
    project_dir: Path,
    state: dict[str, Any],
    ops: Sequence[FileOp],
    next_state: dict[str, Any] | None,
    *,
    command: str,
    metadata: dict[str, Any] | None = None,
    allow_deliverable_replace: Iterable[str] = (),
    validate: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Prepare and commit one transaction, rolling back on failure."""

    transaction = new_transaction(project_dir, {"command": command, **(metadata or {})})
    transaction.ops = list(ops)
    transaction.next_state = next_state
    try:
        prepare(
            transaction,
            state,
            allow_deliverable_replace=allow_deliverable_replace,
            validate=validate,
        )
    except Exception:
        abort(transaction)
        raise
    return commit(transaction)
