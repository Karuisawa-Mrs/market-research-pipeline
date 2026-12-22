"""Behaviour of the data commands (design sections 5 and 8.2).

Four commands live here:

* `mrp inspect` registers an immutable input and writes a data profile;
* `mrp track set` / `mrp track status` set and report the data tracks;
* `mrp quality` cleans a dataset into a new derived dataset that keeps the
  row markers and stays traceable to its parent;
* `mrp simulate` generates a deterministic simulated dataset with its audit
  and distribution table.

Every command follows the transaction discipline of design section 3.5: all
provenance checks run first, the files are staged, and the state is replaced
atomically at the end. A provenance conflict therefore leaves the project
untouched and exits with code 3.

The command behaviour lives here, the CLI layer only parses arguments.
"""

from __future__ import annotations

import ast
import json
import math
import operator
from pathlib import Path
from typing import Any

from mrp.algorithms.simulate import simulate_responses
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_bytes, sha256_file
from mrp.engine import paths as path_guard
from mrp.engine import plans as plan_engine
from mrp.engine import provenance, registry, tracks
from mrp.engine.lock import project_lock
from mrp.engine.state import load_state, utc_now
from mrp.engine.transaction import FileOp, run_transaction

__all__ = [
    "inspect_command",
    "quality_command",
    "simulate_command",
    "track_set_command",
    "track_status_command",
]


ORIGINS: tuple[str, ...] = ("real", "simulated", "unknown")

_DERIVE_OBJECT = "quality plan operations derive"
_MAX_DERIVE_EXPRESSION_LENGTH = 4096
_MAX_DERIVE_NODES = 256
_MAX_DERIVE_DEPTH = 32
_MAX_DERIVE_POWER = 64
_MAX_DERIVE_INTEGER_BITS = 128
_MAX_DERIVE_STRING_LENGTH = 1024

_SPREADSHEET_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
_SPREADSHEET_FORMULA_OPERATORS = ("=", "+", "-", "@")

_DERIVE_ARITHMETIC_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_DERIVE_ARITHMETIC_OPS = tuple(_DERIVE_ARITHMETIC_OPERATORS)
_DERIVE_COMPARISON_OPERATORS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
_DERIVE_COMPARISON_OPS = tuple(_DERIVE_COMPARISON_OPERATORS)


def _json_safe(value: Any) -> Any:
    """Return a JSON serialisable form of a numpy or pandas scalar."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "item"):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


def _load_dataset(path: Path, sheet: str | int | None = None) -> Any:
    """Read a dataset into a dataframe, converting IO failures into errors."""

    import pandas as pd

    if not path.is_file():
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(path),
            reason="输入文件不存在：" + str(path),
            fix=["确认 --input 路径，或先创建该文件"],
        )
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            return pd.read_csv(path)
        if suffix in {".xlsx", ".xlsm", ".xls"}:
            return pd.read_excel(path, sheet_name=0 if sheet is None else sheet)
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


def _variable_kind(series: Any) -> str:
    """Return the analytic kind of one column (v1 io.variable_kind)."""

    import pandas as pd

    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_numeric_dtype(series):
        unique = series.nunique(dropna=True)
        if unique <= 12 and unique / max(len(series), 1) < 0.2:
            return "numeric_discrete"
        return "numeric_continuous"
    unique = series.nunique(dropna=True)
    if unique <= min(50, max(12, int(len(series) * 0.2))):
        return "categorical"
    return "text_or_identifier"


def _numeric_summary(series: Any) -> dict[str, Any] | None:
    """Return the five-number summary of one numeric column."""

    import pandas as pd

    numeric = pd.to_numeric(series, errors="coerce").dropna()
    if numeric.empty:
        return None
    if pd.api.types.is_bool_dtype(numeric.dtype):
        # pandas keeps booleans as bool here; quantile would hand them to
        # NumPy's numeric interpolation, which rejects boolean subtraction.
        # Summarise false/true as 0/1 without altering the dataset itself.
        numeric = numeric.astype("int64").astype("float64")
    quantiles = numeric.quantile([0.25, 0.5, 0.75])
    return {
        "min": _json_safe(numeric.min()),
        "q1": _json_safe(quantiles.loc[0.25]),
        "median": _json_safe(quantiles.loc[0.5]),
        "mean": _json_safe(numeric.mean()),
        "q3": _json_safe(quantiles.loc[0.75]),
        "max": _json_safe(numeric.max()),
        "std": _json_safe(numeric.std(ddof=1)) if len(numeric) > 1 else None,
    }


def _data_profile(
    frame: Any,
    relative_path: str,
    digest: str | None = None,
    *,
    include_value_previews: bool = False,
) -> dict[str, Any]:
    """Build the data profile of one dataset (v1 io.inspect_dataset).

    Raw value previews are withheld unless the caller deliberately opts in;
    schema, missingness, cardinality and numeric summaries stay available.
    """

    import pandas as pd

    previews_included = bool(include_value_previews)
    columns: list[dict[str, Any]] = []
    for name in frame.columns:
        series = frame[name]
        column = {
            "name": str(name),
            "dtype": str(series.dtype),
            "kind": _variable_kind(series),
            "missing_count": int(series.isna().sum()),
            "missing_rate": float(series.isna().mean()),
            "unique_count": int(series.nunique(dropna=True)),
        }
        if previews_included:
            column["sample_values"] = [
                _json_safe(item) for item in series.dropna().head(5).tolist()
            ]
        if pd.api.types.is_numeric_dtype(series):
            column["numeric_summary"] = _numeric_summary(series)
        columns.append(column)
    return {
        "generated_at": utc_now(),
        "input": relative_path,
        "sha256": digest if digest is not None else "",
        "value_previews_included": previews_included,
        "value_preview_policy": (
            "included_by_explicit_opt_in" if previews_included else "withheld_by_default"
        ),
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "duplicate_row_count": int(frame.duplicated().sum()),
        "fully_missing_columns": [
            str(name) for name in frame.columns if frame[name].isna().all()
        ],
        "row_marker_columns": [
            name for name in provenance.MARKER_COLUMNS if name in list(frame.columns)
        ],
        "columns": columns,
    }


def _needs_spreadsheet_escape(value: str) -> bool:
    """Report whether a text cell could be read as a spreadsheet formula."""

    if not value:
        return False
    if value[0] in _SPREADSHEET_FORMULA_PREFIXES:
        return True
    return value.lstrip().startswith(_SPREADSHEET_FORMULA_OPERATORS)


def _spreadsheet_safe_cell(value: Any) -> Any:
    """Prefix risky text cells with an apostrophe; leave every other value alone."""

    if isinstance(value, str) and _needs_spreadsheet_escape(value):
        return "'" + value
    return value


def _spreadsheet_safe_frame(frame: Any) -> Any:
    """Return a copy with formula-leading text cells neutralised, or the frame itself.

    Numeric, boolean, datetime and missing cells are never rewritten, so the
    exported numbers keep their dtype and precision. Only string values whose
    first visible character can start a spreadsheet formula are prefixed.
    """

    sanitized: Any = None
    for position in range(len(frame.columns)):
        series = frame.iloc[:, position]
        replacements: dict[int, str] = {}
        for offset, value in enumerate(series.tolist()):
            if isinstance(value, str) and _needs_spreadsheet_escape(value):
                replacements[offset] = "'" + value
        if not replacements:
            continue
        if sanitized is None:
            sanitized = frame.copy(deep=True)
        safe_column = sanitized.iloc[:, position].astype(object).copy()
        for offset, replacement in replacements.items():
            safe_column.iloc[offset] = replacement
        sanitized.isetitem(position, safe_column)
    return frame if sanitized is None else sanitized


def _data_dictionary(profile: dict[str, Any]) -> bytes:
    """Render the data dictionary of one profile as CSV bytes."""

    import csv
    import io

    fields = [
        "name",
        "dtype",
        "kind",
        "missing_count",
        "missing_rate",
        "unique_count",
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for column in profile["columns"]:
        writer.writerow(
            {
                field: _spreadsheet_safe_cell(column.get(field))
                for field in fields
            }
        )
    return buffer.getvalue().encode("utf-8")


def _json_bytes(payload: Any) -> bytes:
    """Render one JSON document as UTF-8 bytes with a trailing newline."""

    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + chr(10)
    ).encode("utf-8")


def _csv_bytes(frame: Any) -> bytes:
    """Render one dataframe as CSV bytes with formula-safe text cells.

    The input frame is not modified: internal analysis and profiling keep the
    original values, and only the serialized CSV neutralises formula-leading
    strings with a leading apostrophe.
    """

    safe_frame = _spreadsheet_safe_frame(frame)
    return safe_frame.to_csv(
        index=False, encoding="utf-8", lineterminator="\n"
    ).encode("utf-8")


def _require_project_relative(value: str, *, label: str) -> str:
    """Return the project relative form of one planned output path."""

    candidate = Path(value)
    if candidate.is_absolute():
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=value,
            reason=label + "必须是项目内的相对路径：" + value,
            fix=["把路径改成项目内的相对路径，例如 inputs/IN-001/cleaned.csv"],
        )
    normalized = candidate.as_posix()
    if normalized.startswith("/") or ".." in Path(normalized).parts:
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=value,
            reason=label + "路径越界：" + value,
            fix=["把路径改成项目内的相对路径，例如 inputs/IN-001/cleaned.csv"],
        )
    return normalized


def _assert_markers_preserved(parent: Any, child: Any, object_name: str) -> None:
    """Refuse a cleaning that deletes or rewrites the row marker columns.

    Design section 5.2 item 6: the row markers must survive the cleaning
    unchanged, including the simulation marker and the plan hash column.
    """

    parent_columns = list(parent.columns)
    child_columns = list(child.columns)
    for column in provenance.MARKER_COLUMNS:
        if column not in parent_columns:
            continue
        if column not in child_columns:
            raise MrpError(
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                object=object_name,
                reason="清洗删除了行级标记列：" + column,
                fix=[
                    "清洗计划不得删除或改写行级标记列",
                    "改用只处理业务列的清洗操作",
                ],
                details={"missing_columns": [column]},
            )
        parent_values = set(parent[column].astype(str))
        child_values = set(child[column].astype(str))
        if not child_values.issubset(parent_values):
            raise MrpError(
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID,
                object=object_name,
                reason="清洗改写了行级标记列：" + column,
                fix=[
                    "清洗计划不得删除或改写行级标记列",
                    "改用只处理业务列的清洗操作",
                ],
                details={"changed_columns": [column]},
            )


def _require_input_path(relative_path: str, *, label: str) -> str:
    """Require that a dataset path lives under the inputs directory.

    A derived dataset is registered as an input, and the state model keeps
    every registered input under inputs/. The check gives the user a precise
    message instead of a schema failure later.
    """

    if not relative_path.startswith("inputs/"):
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=relative_path,
            reason=label + "必须位于 inputs/ 目录下，因为它是登记为输入的数据集：" + relative_path,
            fix=[
                "把输出路径改成 inputs/ 下的新版本路径，例如 inputs/IN-002/cleaned.csv",
                "已登记的输入不可覆盖，每次改写都写到一个新的版本路径",
            ],
        )
    return relative_path


def _protected_paths(root: Path, state: dict[str, Any]) -> list[Path]:
    """Return every registered file that an output may not overwrite."""

    from mrp.engine.transaction import protected_paths

    return protected_paths(root, state)


def _assert_output_allowed(
    root: Path,
    state: dict[str, Any],
    relative_path: str,
    *,
    label: str,
) -> None:
    """Apply the path protection rules to one planned output."""

    absolute = root / relative_path
    protected = _protected_paths(root, state)
    path_guard.assert_no_dangerous_relative(relative_path, label)
    path_guard.assert_inside_project(absolute, root, label)
    path_guard.assert_no_symlink_escape(absolute, root, label)
    path_guard.assert_not_protected_directory(absolute, label, project_root=root)
    path_guard.assert_not_overlapping(absolute, protected, label)
    path_guard.assert_output_not_overwriting(absolute, protected, label)
    if absolute.exists():
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=relative_path,
            reason=label + "会覆盖一个既有文件：" + relative_path,
            fix=[
                "改用一个新路径，或先登记该文件再重试",
                "若确实要替换交付视图，请通过事务引擎的受控 op 执行",
            ],
            details={"existing": str(absolute)},
        )


def _relative_to_root(root: Path, path: Path) -> str | None:
    """Return the project relative form of a path inside the project."""

    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def _plan_document(root: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Read the immutable plan document of a registered plan."""

    path = root / plan["path"]
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=plan["path"],
            reason="计划文件不是合法 JSON：" + str(exc),
            fix=["重新提交该计划版本"],
        ) from exc


def inspect_command(
    project_dir: Path,
    *,
    input_path: Path,
    origin: str,
    sheet: str | int | None = None,
    include_value_previews: bool = False,
) -> dict[str, Any]:
    """Register one immutable input and write its data profile.

    The input is copied into inputs/IN-xxx/ when it lives outside the
    project, so the registered file never changes under the project. A
    simulated input is checked for its row markers; an external dataset that
    carries the simulated marker but no simulation audit is registered for
    inspection only and is refused when it is used as an analysis track
    dataset (design section 5.2 item 5).

    Raw value previews are withheld from the profile and command output by
    default. ``include_value_previews=True`` is an explicit opt-in that writes
    the first five non-null values per column into both locations.
    """

    root = Path(project_dir).resolve()
    state = load_state(root)
    if origin not in ORIGINS:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--origin",
            reason="未知的输入来源：" + str(origin),
            fix=["使用 real、simulated 或 unknown"],
        )
    source = Path(input_path).expanduser()
    if not source.is_absolute():
        source = (Path.cwd() / source).resolve()
    if not source.is_file():
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(source),
            reason="输入文件不存在：" + str(source),
            fix=["确认 --input 路径，或先创建该文件"],
        )

    inside = _relative_to_root(root, source)
    payload = source.read_bytes()
    frame = _load_dataset(source, sheet=sheet)

    warnings: list[str] = []
    marker_report: dict[str, Any] = {}
    if origin == "simulated":
        try:
            marker_report = provenance.check_row_markers(
                frame,
                origin="simulated",
                object_name=str(source),
            )
        except MrpError as exc:
            if exc.code != ErrorCode.PROVENANCE_ROW_MARKER_INVALID.value:
                raise
            warnings.append(exc.reason)
            marker_report = {"row_marker_verified": False, "reason": exc.reason}
        warnings.append(
            "inspect 登记的模拟输入没有模拟审计产物，只能在查看阶段使用，"
            "不能成为分析轨数据集；需要分析轨数据集请用 mrp simulate 生成。"
        )
    else:
        try:
            marker_report = provenance.check_row_markers(
                frame,
                origin="real",
                object_name=str(source),
            )
        except MrpError as exc:
            if exc.code != ErrorCode.PROVENANCE_ROW_MARKER_INVALID.value:
                raise
            warnings.append(exc.reason)
            marker_report = {"row_marker_verified": False, "reason": exc.reason}

    with project_lock(root, "inspect"):
        next_state = json.loads(json.dumps(state))
        input_id = registry.next_id(
            "input", [item["id"] for item in next_state["inputs"]]
        )
        if inside is not None and inside.startswith("inputs/"):
            relative_path = inside
            payload = None
        else:
            suffix = source.suffix.lower() or ".csv"
            relative_path = "inputs/" + input_id + "/dataset" + suffix
        if payload is None:
            digest = sha256_file(source)
            size = source.stat().st_size
        else:
            digest = sha256_bytes(payload)
            size = len(payload)
        input_record = registry.register_input(
            next_state,
            project_dir=root,
            relative_path=relative_path,
            kind="dataset",
            origin=origin,
            row_marker_verified=bool(marker_report.get("row_marker_verified")),
            simulation_audit_id=None,
            sha256=digest,
            bytes_count=size,
        )
        if include_value_previews:
            warnings.append(
                "已按显式选择在数据画像与命令输出中包含原始值预览；"
                "这些产物可能含有敏感数据，请按敏感信息管理。"
            )
        profile = _data_profile(
            frame,
            relative_path,
            digest,
            include_value_previews=include_value_previews,
        )
        profile_path = "artifacts/" + input_id + "-data-profile.json"
        dictionary_path = "artifacts/" + input_id + "-data-dictionary.csv"
        profile_bytes = _json_bytes(profile)
        dictionary_bytes = _data_dictionary(profile)
        registry.register_artifact(
            next_state,
            kind="data_profile",
            relative_path=profile_path,
            sha256=sha256_bytes(profile_bytes),
            bytes_count=len(profile_bytes),
            command="inspect",
            inputs=[{"ref": input_record["id"], "sha256": input_record["sha256"]}],
            provenance={
                "track": "real" if origin == "real" else "simulated",
                "origin": origin,
                "chain": [input_record["id"]],
            },
        )
        registry.register_artifact(
            next_state,
            kind="data_dictionary",
            relative_path=dictionary_path,
            sha256=sha256_bytes(dictionary_bytes),
            bytes_count=len(dictionary_bytes),
            command="inspect",
            inputs=[{"ref": input_record["id"], "sha256": input_record["sha256"]}],
            provenance={
                "track": "real" if origin == "real" else "simulated",
                "origin": origin,
                "chain": [input_record["id"]],
            },
        )

        ops: list[FileOp] = []
        if payload is not None:
            ops.append(FileOp(target=relative_path, content=payload))
        ops.append(FileOp(target=profile_path, content=_json_bytes(profile)))
        ops.append(FileOp(target=dictionary_path, content=_data_dictionary(profile)))

        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        run_transaction(
            root,
            state,
            ops,
            next_state,
            command="inspect",
            metadata={"input_id": input_record["id"], "origin": origin},
        )
    return {
        "project_dir": str(root),
        "input": input_record,
        "profile_path": profile_path,
        "dictionary_path": dictionary_path,
        "profile": profile,
        "row_markers": marker_report,
        "warnings": warnings,
        "verified_for_analysis": bool(marker_report.get("row_marker_verified"))
        and origin != "simulated",
    }


def track_status_command(project_dir: Path) -> dict[str, Any]:
    """Report the two track slots and the derived track mode."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    result = tracks.track_status(state)
    result["project_dir"] = str(root)
    result["inputs"] = [
        {
            "id": item["id"],
            "path": item["path"],
            "origin": item["origin"],
            "sha256": item["sha256"],
            "row_marker_verified": item["row_marker_verified"],
            "simulation_audit_id": item["simulation_audit_id"],
        }
        for item in state["inputs"]
    ]
    return result


def track_set_command(
    project_dir: Path,
    *,
    slot: str,
    dataset_input_id: str,
    decision_id: str,
) -> dict[str, Any]:
    """Set one track slot to a registered dataset and propagate the effect.

    The dataset is verified with the provenance gate before anything is
    written. Switching the analysis track invalidates the downstream
    artifacts, because the results of the previous track no longer describe
    the current one.
    """

    from mrp.engine import invalidation

    root = Path(project_dir).resolve()
    state = load_state(root)
    with project_lock(root, "track set"):
        next_state = json.loads(json.dumps(state))
        previous = next_state["tracks"].get(slot)
        result = tracks.register_track(
            next_state,
            root,
            slot=slot,
            dataset_input_id=dataset_input_id,
            decision_id=decision_id,
        )
        previous_input_id = (
            previous.get("dataset_input_id") if isinstance(previous, dict) else None
        )
        # Both datasets are roots: the results of the previous track no
        # longer describe the current one, and the results that consumed the
        # new dataset were produced before the track was bound, so they were
        # never checked against it.
        roots = [dataset_input_id]
        if previous_input_id and previous_input_id != dataset_input_id:
            roots.append(previous_input_id)
        if previous_input_id == dataset_input_id:
            # 幂等重申：槽位已绑定同一数据集，没有轨道变更，不得把该数据集的审计、
            # 分布表与既有结果误标失效（它们正是当前轨的有效依据）。
            propagation = {
                "invalidated": [],
                "stale_reviews": [],
                "release_status_before": next_state["release"]["status"],
                "release_status_after": next_state["release"]["status"],
            }
        else:
            propagation = invalidation.propagate(
                next_state,
                cause="数据轨切换：" + slot + " 轨改为 " + dataset_input_id,
                cause_ref=decision_id,
                input_ids=roots,
            )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        run_transaction(
            root,
            state,
            [],
            next_state,
            command="track set",
            metadata={"slot": slot, "dataset_input_id": dataset_input_id},
        )
    result["project_dir"] = str(root)
    result["previous_track"] = previous
    result["invalidated"] = propagation["invalidated"]
    result["stale_reviews"] = propagation["stale_reviews"]
    result["release_status_before"] = propagation["release_status_before"]
    result["release_status_after"] = propagation["release_status_after"]
    result["tracks"] = next_state["tracks"]
    return result


def _derive_error(new_column: Any, reason: str) -> MrpError:
    """Build the structured error of one rejected derive expression."""

    return MrpError(
        ErrorCode.INVALID_ARGUMENT,
        object=_DERIVE_OBJECT,
        reason="无法派生列 " + str(new_column) + "：" + reason,
        fix=[
            "派生表达式只使用已有列名（非常规列名用反引号包裹）、数值/布尔/字符串字面量，"
            "以及 + - * / // % **、比较和 & | ~ and or not 逻辑运算",
            "字符串只用于 == 或 != 比较；移除函数调用、属性访问、下标索引及其他代码语法",
            "幂运算的指数必须是绝对值不超过 64 的数值字面量",
        ],
    )


def _expand_backtick_columns(
    expression: str,
    available: set[str],
    new_column: Any,
) -> tuple[str, dict[str, str]]:
    """Replace backtick-quoted column names outside string literals with placeholders.

    Pandas expressions address column names that are not Python identifiers
    with backticks. Replacing them before AST parsing keeps that syntax while
    never letting quoted content reach Python evaluation.
    """

    parts: list[str] = []
    placeholders: dict[str, str] = {}
    index = 0
    cursor = 0
    length = len(expression)
    while cursor < length:
        char = expression[cursor]
        if char in {"'", '"'}:
            delimiter = char * 3 if expression.startswith(char * 3, cursor) else char
            end = cursor + len(delimiter)
            while end < length:
                if expression[end] == "\\":
                    end += 2
                    continue
                if expression.startswith(delimiter, end):
                    end += len(delimiter)
                    break
                end += 1
            else:
                end = length
            end = min(end, length)
            parts.append(expression[cursor:end])
            cursor = end
            continue
        if char == "`":
            closing = expression.find("`", cursor + 1)
            if closing == -1:
                raise _derive_error(new_column, "列名反引号未闭合")
            column_name = expression[cursor + 1 : closing]
            if not column_name:
                raise _derive_error(new_column, "反引号中的列名不能为空")
            if column_name not in available:
                raise _derive_error(new_column, "引用了不存在的列：" + column_name)
            placeholder = placeholders.get(column_name)
            if placeholder is None:
                while True:
                    placeholder = "__mrp_derive_col_" + str(index) + "__"
                    index += 1
                    if (
                        placeholder not in available
                        and placeholder not in expression
                        and placeholder not in placeholders.values()
                    ):
                        break
                placeholders[column_name] = placeholder
            parts.append(placeholder)
            cursor = closing + 1
            continue
        parts.append(char)
        cursor += 1
    return "".join(parts), placeholders


def _numeric_literal_value(node: ast.AST) -> int | float | None:
    """Return the value of a numeric literal, optionally signed, or None."""

    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = node.operand
        if (
            isinstance(operand, ast.Constant)
            and type(operand.value) in {int, float}
        ):
            value = operand.value
            return -value if isinstance(node.op, ast.USub) else value
        return None
    if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
        return node.value
    return None


def _validate_derive_node(
    node: ast.AST,
    *,
    depth: int,
    budget: list[int],
    names: set[str],
    new_column: Any,
) -> None:
    """Whitelist one derive expression AST and reject resource-heavy patterns."""

    budget[0] += 1
    if budget[0] > _MAX_DERIVE_NODES or depth > _MAX_DERIVE_DEPTH:
        raise _derive_error(new_column, "表达式过于复杂（节点数或嵌套深度超限）")

    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            return
        if isinstance(value, int):
            if value.bit_length() > _MAX_DERIVE_INTEGER_BITS:
                raise _derive_error(new_column, "整数字面量超出允许范围")
            return
        if isinstance(value, float):
            if not math.isfinite(value):
                raise _derive_error(new_column, "数值字面量必须是有限数")
            return
        if isinstance(value, str):
            if len(value) > _MAX_DERIVE_STRING_LENGTH:
                raise _derive_error(new_column, "字符串字面量过长")
            return
        raise _derive_error(new_column, "不支持的常量类型：" + type(value).__name__)

    if isinstance(node, ast.Name):
        if not isinstance(node.ctx, ast.Load):
            raise _derive_error(new_column, "只允许读取列值，不允许赋值或名称绑定")
        if node.id not in names:
            raise _derive_error(new_column, "引用了不存在的列：" + node.id)
        return

    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, _DERIVE_ARITHMETIC_OPS + (ast.BitAnd, ast.BitOr)):
            raise _derive_error(
                new_column, "不支持的运算符：" + type(node.op).__name__
            )
        _validate_derive_node(
            node.left, depth=depth + 1, budget=budget, names=names, new_column=new_column
        )
        _validate_derive_node(
            node.right, depth=depth + 1, budget=budget, names=names, new_column=new_column
        )
        if isinstance(node.op, ast.Pow):
            exponent = _numeric_literal_value(node.right)
            if exponent is None or abs(float(exponent)) > _MAX_DERIVE_POWER:
                raise _derive_error(
                    new_column,
                    "幂运算的指数必须是绝对值不超过 "
                    + str(_MAX_DERIVE_POWER)
                    + " 的数值字面量",
                )
        return

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub, ast.Not, ast.Invert)):
            raise _derive_error(
                new_column, "不支持的运算符：" + type(node.op).__name__
            )
        _validate_derive_node(
            node.operand,
            depth=depth + 1,
            budget=budget,
            names=names,
            new_column=new_column,
        )
        return

    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, (ast.And, ast.Or)):
            raise _derive_error(
                new_column, "不支持的运算符：" + type(node.op).__name__
            )
        for value in node.values:
            _validate_derive_node(
                value, depth=depth + 1, budget=budget, names=names, new_column=new_column
            )
        return

    if isinstance(node, ast.Compare):
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise _derive_error(
                new_column, "不支持链式比较，请拆成多个比较并用 & 或 | 连接"
            )
        op = node.ops[0]
        if not isinstance(op, _DERIVE_COMPARISON_OPS):
            raise _derive_error(
                new_column, "不支持的比较运算符：" + type(op).__name__
            )
        left = node.left
        right = node.comparators[0]
        _validate_derive_node(
            left, depth=depth + 1, budget=budget, names=names, new_column=new_column
        )
        _validate_derive_node(
            right, depth=depth + 1, budget=budget, names=names, new_column=new_column
        )
        has_string_literal = (
            isinstance(left, ast.Constant)
            and isinstance(left.value, str)
            or isinstance(right, ast.Constant)
            and isinstance(right.value, str)
        )
        if has_string_literal and not isinstance(op, (ast.Eq, ast.NotEq)):
            raise _derive_error(new_column, "字符串只支持 == 或 != 比较")
        return

    if isinstance(node, ast.Call):
        raise _derive_error(new_column, "不允许函数调用")
    if isinstance(node, ast.Attribute):
        raise _derive_error(new_column, "不允许属性访问")
    if isinstance(node, (ast.Subscript, ast.Slice)):
        raise _derive_error(new_column, "不允许下标或索引访问")
    raise _derive_error(new_column, "不支持的表达式语法：" + type(node).__name__)


def _parse_derive_expression(
    frame: Any,
    expression: Any,
    new_column: Any,
) -> tuple[ast.AST, dict[str, str]]:
    """Parse and validate one derive expression into a whitelisted AST."""

    if not isinstance(expression, str):
        raise _derive_error(new_column, "派生表达式必须是字符串")
    if not expression.strip():
        raise _derive_error(new_column, "派生表达式不能为空")
    if len(expression) > _MAX_DERIVE_EXPRESSION_LENGTH:
        raise _derive_error(
            new_column,
            "表达式过长（上限 " + str(_MAX_DERIVE_EXPRESSION_LENGTH) + " 字符）",
        )
    available = {str(name) for name in frame.columns if isinstance(name, str)}
    expanded, placeholders = _expand_backtick_columns(
        expression, available, new_column
    )
    try:
        parsed = ast.parse(expanded, mode="eval")
    except (
        SyntaxError,
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
        MemoryError,
    ) as exc:
        detail = exc.msg if isinstance(exc, SyntaxError) else str(exc)
        raise _derive_error(new_column, "表达式语法无效：" + str(detail)) from exc
    _validate_derive_node(
        parsed.body,
        depth=1,
        budget=[0],
        names=available | set(placeholders.values()),
        new_column=new_column,
    )
    return parsed.body, placeholders


def _is_derive_number(value: Any) -> bool:
    """Report whether one evaluated operand is numeric."""

    import pandas as pd

    if isinstance(value, pd.Series):
        return bool(pd.api.types.is_numeric_dtype(value.dtype))
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_derive_boolean(value: Any) -> bool:
    """Report whether one evaluated operand is boolean."""

    import pandas as pd

    if isinstance(value, pd.Series):
        return bool(pd.api.types.is_bool_dtype(value.dtype))
    return isinstance(value, bool)


def _eval_derive_node(node: ast.AST, resolve: Any, new_column: Any) -> Any:
    """Evaluate one validated derive AST node with pandas Series operations."""

    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return resolve(node.id)

    if isinstance(node, ast.BinOp):
        left = _eval_derive_node(node.left, resolve, new_column)
        right = _eval_derive_node(node.right, resolve, new_column)
        if isinstance(node.op, _DERIVE_ARITHMETIC_OPS):
            if isinstance(node.op, ast.Pow) and not (
                isinstance(right, (int, float))
                and not isinstance(right, bool)
                and math.isfinite(float(right))
                and abs(float(right)) <= _MAX_DERIVE_POWER
            ):
                raise _derive_error(
                    new_column, "幂运算的指数必须是绝对值不超过 64 的数值字面量"
                )
            if not (_is_derive_number(left) and _is_derive_number(right)):
                raise _derive_error(
                    new_column, "算术运算只支持数值列与数值字面量"
                )
            return _DERIVE_ARITHMETIC_OPERATORS[type(node.op)](left, right)
        if isinstance(node.op, (ast.BitAnd, ast.BitOr)):
            if not (_is_derive_boolean(left) and _is_derive_boolean(right)):
                raise _derive_error(
                    new_column, "& 与 | 逻辑运算只支持布尔列与布尔字面量"
                )
            return left & right if isinstance(node.op, ast.BitAnd) else left | right
        raise _derive_error(
            new_column, "不支持的运算符：" + type(node.op).__name__
        )

    if isinstance(node, ast.UnaryOp):
        operand = _eval_derive_node(node.operand, resolve, new_column)
        if isinstance(node.op, ast.UAdd):
            if not _is_derive_number(operand):
                raise _derive_error(new_column, "一元 + 只支持数值操作数")
            return operator.pos(operand)
        if isinstance(node.op, ast.USub):
            if not _is_derive_number(operand):
                raise _derive_error(new_column, "一元 - 只支持数值操作数")
            return operator.neg(operand)
        if isinstance(node.op, (ast.Not, ast.Invert)):
            if not _is_derive_boolean(operand):
                raise _derive_error(
                    new_column, "not 与 ~ 逻辑运算只支持布尔列与布尔字面量"
                )
            if isinstance(operand, bool):
                return not operand
            return ~operand
        raise _derive_error(
            new_column, "不支持的运算符：" + type(node.op).__name__
        )

    if isinstance(node, ast.BoolOp):
        values = [
            _eval_derive_node(value, resolve, new_column) for value in node.values
        ]
        if not all(_is_derive_boolean(value) for value in values):
            raise _derive_error(
                new_column, "and 与 or 逻辑运算只支持布尔列与布尔字面量"
            )
        result = values[0]
        for value in values[1:]:
            if isinstance(node.op, ast.And):
                result = result & value
            elif isinstance(node.op, ast.Or):
                result = result | value
            else:
                raise _derive_error(
                    new_column, "不支持的运算符：" + type(node.op).__name__
                )
        return result

    if isinstance(node, ast.Compare):
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise _derive_error(
                new_column, "不支持链式比较，请拆成多个比较并用 & 或 | 连接"
            )
        left = _eval_derive_node(node.left, resolve, new_column)
        right = _eval_derive_node(node.comparators[0], resolve, new_column)
        op = node.ops[0]
        if not isinstance(op, _DERIVE_COMPARISON_OPS):
            raise _derive_error(
                new_column, "不支持的比较运算符：" + type(op).__name__
            )
        if not isinstance(op, (ast.Eq, ast.NotEq)):
            numeric_pair = _is_derive_number(left) and _is_derive_number(right)
            boolean_pair = _is_derive_boolean(left) and _is_derive_boolean(right)
            if not (numeric_pair or boolean_pair):
                raise _derive_error(
                    new_column, "大小比较只支持数值或布尔操作数；字符串只支持 == 或 !="
                )
        return _DERIVE_COMPARISON_OPERATORS[type(op)](left, right)

    if isinstance(node, ast.Call):
        raise _derive_error(new_column, "不允许函数调用")
    if isinstance(node, ast.Attribute):
        raise _derive_error(new_column, "不允许属性访问")
    if isinstance(node, (ast.Subscript, ast.Slice)):
        raise _derive_error(new_column, "不允许下标或索引访问")
    raise _derive_error(new_column, "不支持的表达式语法：" + type(node).__name__)


def _evaluate_derive_expression(
    frame: Any, expression: Any, new_column: Any
) -> Any:
    """Safely evaluate one derive expression against explicit frame columns."""

    import pandas as pd

    node, placeholders = _parse_derive_expression(frame, expression, new_column)
    placeholder_to_column = {
        placeholder: column_name for column_name, placeholder in placeholders.items()
    }
    cache: dict[str, Any] = {}

    def resolve(name: str) -> Any:
        column_name = placeholder_to_column.get(name, name)
        if column_name not in cache:
            series = frame[column_name]
            if not isinstance(series, pd.Series):
                raise _derive_error(
                    new_column, "列名不唯一或不是单列，无法引用：" + str(column_name)
                )
            cache[column_name] = series
        return cache[column_name]

    return _eval_derive_node(node, resolve, new_column)


def _apply_operation(frame: Any, operation: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """Apply one quality operation and report what it changed (v1 semantics)."""

    import numpy as np
    import pandas as pd

    op_type = operation["type"]
    before_rows = len(frame)
    before_missing = int(frame.isna().sum().sum())
    affected = 0

    if op_type == "drop_duplicates":
        columns = operation.get("columns") or None
        if columns:
            _ensure_columns(frame, columns, op_type)
        frame = frame.drop_duplicates(subset=columns).copy()
        affected = before_rows - len(frame)
    elif op_type == "drop_missing":
        columns = operation.get("columns") or []
        _ensure_columns(frame, columns, op_type)
        frame = frame.dropna(subset=columns).copy()
        affected = before_rows - len(frame)
    elif op_type == "impute":
        columns = operation.get("columns") or []
        _ensure_columns(frame, columns, op_type)
        strategy = operation.get("strategy")
        for column in columns:
            missing = frame[column].isna()
            affected += int(missing.sum())
            if not missing.any():
                continue
            if strategy == "median":
                value = pd.to_numeric(frame[column], errors="coerce").median()
            elif strategy == "mean":
                value = pd.to_numeric(frame[column], errors="coerce").mean()
            elif strategy == "mode":
                modes = frame[column].mode(dropna=True)
                if modes.empty:
                    raise MrpError(
                        ErrorCode.INVALID_ARGUMENT,
                        object="quality plan operations",
                        reason="无法对全缺失列取众数：" + column,
                        fix=["改用其他插补策略，或先处理该列"],
                    )
                value = modes.iloc[0]
            elif strategy == "constant":
                value = operation.get("value")
            else:
                raise MrpError(
                    ErrorCode.INVALID_ARGUMENT,
                    object="quality plan operations",
                    reason="不支持的插补策略：" + str(strategy),
                    fix=["使用 median、mean、mode 或 constant"],
                )
            frame.loc[missing, column] = value
    elif op_type == "range_to_missing":
        column = operation["column"]
        _ensure_columns(frame, [column], op_type)
        numeric = pd.to_numeric(frame[column], errors="coerce")
        invalid = pd.Series(False, index=frame.index)
        if "minimum" in operation:
            invalid |= numeric < operation["minimum"]
        if "maximum" in operation:
            invalid |= numeric > operation["maximum"]
        affected = int(invalid.sum())
        frame.loc[invalid, column] = np.nan
    elif op_type == "reverse_score":
        column = operation["column"]
        _ensure_columns(frame, [column], op_type)
        minimum = operation["minimum"]
        maximum = operation["maximum"]
        numeric = pd.to_numeric(frame[column], errors="coerce")
        affected = int(numeric.notna().sum())
        frame[column] = minimum + maximum - numeric
    elif op_type == "derive":
        new_column = operation["new_column"]
        expression = operation["expression"]
        try:
            frame[new_column] = _evaluate_derive_expression(
                frame, expression, new_column
            )
        except MrpError:
            raise
        except Exception as exc:  # noqa: BLE001 - boundary converts eval failures
            raise _derive_error(
                new_column, "派生计算失败：" + str(exc)
            ) from exc
        affected = int(frame[new_column].notna().sum())
    else:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="quality plan operations",
            reason="不支持的清洗操作：" + str(op_type),
            fix=[
                "使用 drop_duplicates、drop_missing、impute、range_to_missing、"
                "reverse_score 或 derive",
            ],
        )

    return frame, {
        "type": op_type,
        "affected": affected,
        "rows_before": before_rows,
        "rows_after": len(frame),
        "missing_before": before_missing,
        "missing_after": int(frame.isna().sum().sum()),
    }


def _ensure_columns(frame: Any, columns: list[str], context: str) -> None:
    """Refuse an operation that references a column the dataset does not have."""

    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="quality plan operations",
            reason=context + " 引用了不存在的列：" + "、".join(missing),
            fix=["检查计划中的列名，或先用 mrp inspect 查看数据字典"],
        )


def _quality_report(frame: Any, weight: str | None = None) -> dict[str, Any]:
    """Compute the quality report of one dataset (v1 quality.quality_report)."""

    import numpy as np

    missing = {
        str(column): {
            "count": int(frame[column].isna().sum()),
            "rate": float(frame[column].isna().mean()),
        }
        for column in frame.columns
        if frame[column].isna().any()
    }
    outliers: dict[str, Any] = {}
    for column in frame.select_dtypes(include=[np.number]).columns:
        series = np.asarray(frame[column], dtype=float)
        series = series[~np.isnan(series)]
        if len(series) < 4:
            continue
        q1, q3 = np.percentile(series, [25, 75])
        iqr = q3 - q1
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        count = int(((series < lower) | (series > upper)).sum())
        if count:
            outliers[str(column)] = {
                "rule": "1.5_iqr",
                "count": count,
                "lower": float(lower),
                "upper": float(upper),
            }

    weight_report = None
    if weight:
        _ensure_columns(frame, [weight], "Weight check")
        weights = np.asarray(frame[weight], dtype=float)
        valid = weights[~np.isnan(weights)]
        sum_w = float(valid.sum())
        sum_w2 = float((valid**2).sum())
        weight_report = {
            "column": weight,
            "missing_count": int(np.isnan(weights).sum()),
            "nonpositive_count": int((valid <= 0).sum()),
            "minimum": float(valid.min()) if len(valid) else None,
            "maximum": float(valid.max()) if len(valid) else None,
            "effective_sample_size": (sum_w**2 / sum_w2) if sum_w2 > 0 else None,
        }

    return {
        "generated_at": utc_now(),
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "duplicate_rows": int(frame.duplicated().sum()),
        "missing": missing,
        "iqr_outlier_flags": outliers,
        "constant_columns": [
            str(column) for column in frame.columns if frame[column].nunique(dropna=True) <= 1
        ],
        "weight": weight_report,
        "warning": "Flags require a confirmed decision; they are not automatic deletion rules.",
    }


def _report_markdown(report: dict[str, Any]) -> bytes:
    """Render the quality report as markdown bytes (v1 quality.report_markdown)."""

    lines = [
        "# Data Quality Report",
        "",
        "- Rows: " + str(report["row_count"]),
        "- Columns: " + str(report["column_count"]),
        "- Duplicate rows: " + str(report["duplicate_rows"]),
        "- Columns with missing values: " + str(len(report["missing"])),
        "- Numeric columns with IQR flags: " + str(len(report["iqr_outlier_flags"])),
        "",
        "> Flags identify review targets. They do not authorize row deletion or value replacement.",
        "",
    ]
    if report["missing"]:
        lines.extend(["## Missing Values", "", "| Variable | Count | Rate |", "|---|---:|---:|"])
        for name, item in report["missing"].items():
            lines.append(
                "| " + name + " | " + str(item["count"]) + " | " + format(item["rate"], ".2%") + " |"
            )
        lines.append("")
    if report["iqr_outlier_flags"]:
        lines.extend(
            ["## IQR Flags", "", "| Variable | Count | Lower | Upper |", "|---|---:|---:|---:|"]
        )
        for name, item in report["iqr_outlier_flags"].items():
            lines.append(
                "| "
                + name
                + " | "
                + str(item["count"])
                + " | "
                + format(item["lower"], ".4g")
                + " | "
                + format(item["upper"], ".4g")
                + " |"
            )
        lines.append("")
    return ("\n".join(lines)).encode("utf-8")


def quality_command(
    project_dir: Path,
    *,
    plan_id: str,
    include_value_previews: bool = False,
) -> dict[str, Any]:
    """Clean a dataset into a new derived dataset that keeps its provenance.

    The quality plan must be confirmed. The output is a new registered input
    that records its parent dataset and the quality plan, and the row marker
    columns must survive the cleaning unchanged (design section 5.2 item 6).
    The downstream artifacts that consumed the parent dataset are invalidated.

    The exported CSV neutralises formula-leading text cells and the derived
    data profile withholds raw value previews unless the caller explicitly
    opts in with ``include_value_previews=True``. The derived CSV is itself
    registered as an input, so reloading a neutralised text cell yields the
    apostrophe prefix; numeric values and in-memory profiling are unchanged.
    """

    from mrp.engine import invalidation

    root = Path(project_dir).resolve()
    state = load_state(root)
    plan = plan_engine.require_confirmed_plan(state, plan_id, root)
    if plan["type"] != "quality":
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=plan_id,
            reason="质量命令只能执行 quality 计划，该计划类型为 " + str(plan["type"]),
            fix=["用 mrp plan list --dir <project> 查看计划类型"],
        )
    document = _plan_document(root, plan)

    parent_relative = _require_project_relative(str(document["input"]), label="质量计划输入")
    parent_entry = next(
        (item for item in state["inputs"] if item["path"] == parent_relative), None
    )
    if parent_entry is None:
        raise MrpError(
            ErrorCode.PROVENANCE_TRACK_CONFLICT,
            parent_relative,
            "质量计划引用的输入未登记：" + parent_relative,
            [
                "用 mrp inspect 登记该数据集",
                "或把质量计划的 input 改为已登记的数据集路径",
            ],
            details={"plan_id": plan_id, "input": parent_relative},
        )

    report = provenance.verify_dataset(
        state,
        root,
        dataset_input_id=parent_entry["id"],
        release_class=state["release"].get("release_class"),
        object_name=parent_relative,
    )

    parent_path = root / parent_entry["path"]
    frame = _load_dataset(parent_path)
    quality = _quality_report(frame)
    operation_log: list[dict[str, Any]] = []
    cleaned = frame.copy()
    for operation in document["operations"]:
        cleaned, log_item = _apply_operation(cleaned, operation)
        operation_log.append(log_item)

    _assert_markers_preserved(frame, cleaned, parent_relative)

    output_relative = _require_project_relative(
        str(document.get("output") or "artifacts/cleaned-data.csv"), label="质量计划输出"
    )
    _require_input_path(output_relative, label="质量计划输出")
    _assert_output_allowed(root, state, output_relative, label="质量清洗")

    cleaned_bytes = _csv_bytes(cleaned)
    cleaned_sha256 = sha256_bytes(cleaned_bytes)

    with project_lock(root, "quality"):
        next_state = json.loads(json.dumps(state))
        # 先让旧数据集的下游产物失效，再登记本次清洗新产出的派生数据集、画像与处理日志；
        # 否则刚登记的 profile/log 会被自己触发的传播误标为 invalidated。
        propagation = invalidation.propagate(
            next_state,
            cause="质量清洗改写了数据集：" + parent_entry["id"],
            cause_ref=plan_id,
            input_ids=[parent_entry["id"]],
        )
        input_id = registry.next_id(
            "input", [item["id"] for item in next_state["inputs"]]
        )
        derived_entry = registry.register_input(
            next_state,
            project_dir=root,
            relative_path=output_relative,
            kind="dataset",
            origin=str(parent_entry["origin"]),
            row_marker_verified=bool(report.row_marker_verified),
            simulation_audit_id=parent_entry.get("simulation_audit_id"),
            sha256=cleaned_sha256,
            bytes_count=len(cleaned_bytes),
        )
        parent_provenance = parent_entry.get("provenance") or {}
        lineage = [*report.provenance_chain, str(parent_entry["id"])]
        derived_entry["provenance"] = {
            "parent_input_id": parent_entry["id"],
            "chain": lineage,
            "quality_plan_id": plan_id,
            "quality_plan_sha256": plan["sha256"],
            "simulation_audit_id": parent_entry.get("simulation_audit_id"),
            "simulation_plan_sha256": parent_provenance.get("simulation_plan_sha256"),
        }
        profile = _data_profile(
            cleaned,
            output_relative,
            cleaned_sha256,
            include_value_previews=include_value_previews,
        )
        profile_bytes = _json_bytes(profile)
        log_document = {
            "generated_at": utc_now(),
            "input": parent_entry["path"],
            "input_sha256": parent_entry["sha256"],
            "input_id": parent_entry["id"],
            "output": output_relative,
            "output_sha256": cleaned_sha256,
            "output_id": derived_entry["id"],
            "quality_plan_id": plan_id,
            "quality_plan_sha256": plan["sha256"],
            "operations": operation_log,
        }
        profile_path = "artifacts/" + input_id + "-data-profile.json"
        log_path = "artifacts/" + input_id + "-data-processing-log.json"
        registry.register_artifact(
            next_state,
            kind="data_profile",
            relative_path=profile_path,
            sha256=sha256_bytes(profile_bytes),
            bytes_count=len(profile_bytes),
            command="quality",
            plan_id=plan_id,
            inputs=[{"ref": derived_entry["id"], "sha256": cleaned_sha256}],
            provenance={
                "track": report.track,
                "origin": report.origin,
                "chain": [parent_entry["id"], derived_entry["id"]],
            },
        )
        registry.register_artifact(
            next_state,
            kind="data_processing_log",
            relative_path=log_path,
            sha256=sha256_bytes(_json_bytes(log_document)),
            bytes_count=len(_json_bytes(log_document)),
            command="quality",
            plan_id=plan_id,
            inputs=[{"ref": parent_entry["id"], "sha256": parent_entry["sha256"]}],
            provenance={
                "track": report.track,
                "origin": report.origin,
                "chain": [parent_entry["id"]],
            },
        )
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        run_transaction(
            root,
            state,
            [
                FileOp(target=output_relative, content=cleaned_bytes),
                FileOp(target=profile_path, content=_json_bytes(profile)),
                FileOp(target=log_path, content=_json_bytes(log_document)),
            ],
            next_state,
            command="quality",
            metadata={"plan_id": plan_id, "input_id": parent_entry["id"]},
        )
    return {
        "project_dir": str(root),
        "plan_id": plan_id,
        "input": parent_entry,
        "derived_dataset": derived_entry,
        "output_path": output_relative,
        "output_sha256": cleaned_sha256,
        "quality_report": quality,
        "quality_report_markdown_path": "artifacts/" + input_id + "-quality-report.md",
        "operations": operation_log,
        "provenance": derived_entry["provenance"],
        "row_markers_preserved": report.row_marker_verified,
        "invalidated": propagation["invalidated"],
        "stale_reviews": propagation["stale_reviews"],
        "verification": report.to_dict(),
    }


def _require_dual_ratio_confirmation(document: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Check the dual ratio confirmation of a simulation plan.

    The simulation track needs two confirmed ratio families: the coverage
    ratio (how much of the planned sample is generated) and the key
    distribution proportions (what the generated rows look like). Both come
    from the confirmed plan, so neither may be filled in by the runtime.
    """

    coverage = document.get("coverage_ratio")
    if coverage is None or not (0 < float(coverage) <= 1):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="simulation plan coverage_ratio",
            reason="模拟计划缺少有效的覆盖比例：" + str(coverage),
            fix=["在已确认的模拟计划中填写 0 到 1 之间的 coverage_ratio"],
        )
    distributions = document.get("key_distributions") or []
    for entry in distributions:
        total = sum(
            float(item["proportion"]) for item in entry.get("probabilities", [])
        )
        if abs(total - 1.0) > 1e-8:
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object="simulation plan key_distributions",
                reason="关键分布 "
                + str(entry.get("variable"))
                + " 的比例之和为 "
                + str(total)
                + "，不等于 1",
                fix=["在已确认的模拟计划中修正该关键分布的比例"],
            )
    return {
        "coverage_ratio": float(coverage),
        "key_distribution_count": len(distributions),
        "plan_id": plan["id"],
        "plan_sha256": plan["sha256"],
        "decision_id": plan.get("decision_id"),
    }


def _resolve_plan_document(
    root: Path,
    state: dict[str, Any],
    relative_path: str,
    plan_type: str,
) -> dict[str, Any]:
    """Return the registered plan document of the given relative path."""

    for entry in state["plans"]:
        if entry["path"] == relative_path and entry["type"] == plan_type:
            return _plan_document(root, entry)
    raise MrpError(
        ErrorCode.FILE_NOT_FOUND,
        object=relative_path,
        reason="模拟计划引用的 "
        + plan_type
        + " 计划未登记：" + relative_path,
        fix=[
            "先用 mrp plan submit 提交该计划",
            "或把模拟计划中的 " + plan_type + " 路径改为已登记的计划",
        ],
        details={"plan_type": plan_type, "path": relative_path},
    )


def simulate_command(project_dir: Path, *, plan_id: str) -> dict[str, Any]:
    """Generate a deterministic simulated dataset with its audit.

    The simulation plan must be confirmed and carry both ratio families. The
    generated dataset is registered as a simulated input with its audit, and
    the project moves to the simulated rehearsal track. A real input is never
    overwritten (design section 5.2 and section 8.2).
    """

    root = Path(project_dir).resolve()
    state = load_state(root)
    plan = plan_engine.require_confirmed_plan(state, plan_id, root)
    if plan["type"] != "simulation":
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=plan_id,
            reason="模拟命令只能执行 simulation 计划，该计划类型为 " + str(plan["type"]),
            fix=["用 mrp plan list --dir <project> 查看计划类型"],
        )
    document = _plan_document(root, plan)
    ratios = _require_dual_ratio_confirmation(document, plan)

    questionnaire_path = _require_project_relative(
        str(document["questionnaire_spec"]), label="模拟计划的问卷计划路径"
    )
    sampling_path = _require_project_relative(
        str(document["sampling_plan"]), label="模拟计划的抽样计划路径"
    )
    questionnaire = _resolve_plan_document(root, state, questionnaire_path, "questionnaire")
    sampling = _resolve_plan_document(root, state, sampling_path, "sampling")
    if questionnaire.get("status") != "confirmed":
        raise MrpError(
            ErrorCode.PLAN_NOT_CONFIRMED,
            object=questionnaire_path,
            reason="模拟计划引用的问卷计划未确认",
            fix=["先确认问卷计划，再执行模拟"],
        )
    if sampling.get("status") != "confirmed":
        raise MrpError(
            ErrorCode.PLAN_NOT_CONFIRMED,
            object=sampling_path,
            reason="模拟计划引用的抽样计划未确认",
            fix=["先确认抽样计划，再执行模拟"],
        )

    output_relative = _require_project_relative(str(document["output"]), label="模拟输出")
    _require_input_path(output_relative, label="模拟输出")
    _assert_output_allowed(root, state, output_relative, label="模拟输出")

    simulation_plan_sha256 = plan["sha256"]
    result = simulate_responses(
        document,
        questionnaire,
        sampling,
        simulation_plan_sha256=simulation_plan_sha256,
    )
    frame = result["frame"]
    marker_report = provenance.check_row_markers(
        frame,
        origin="simulated",
        object_name=output_relative,
        expected_plan_sha256=simulation_plan_sha256,
    )
    dataset_bytes = _csv_bytes(frame)
    dataset_sha256 = sha256_bytes(dataset_bytes)
    distribution_bytes = _csv_bytes(_distribution_frame(result["distribution_rows"]))

    audit_document = {
        "schema_version": "2.0",
        "generated_at": utc_now(),
        "purpose": document["purpose"],
        "data_origin": "simulated",
        "release_class": "rehearsal",
        "simulation_plan_id": plan_id,
        "simulation_plan": plan["path"],
        "simulation_plan_sha256": simulation_plan_sha256,
        "questionnaire_spec": questionnaire_path,
        "questionnaire_sha256": _plan_sha256(state, questionnaire_path),
        "sampling_plan": sampling_path,
        "sampling_sha256": _plan_sha256(state, sampling_path),
        "planned_sample_size": document["planned_sample_size"],
        "coverage_ratio": document["coverage_ratio"],
        "generated_row_count": result["generated_row_count"],
        "minimum_runnable_n": document["minimum_runnable_n"],
        "minimum_runnable_basis": document["minimum_runnable_basis"],
        "seed": document["seed"],
        "output": output_relative,
        "output_sha256": dataset_sha256,
        "key_distributions": result["key_distributions"],
        "construct_profiles": result["construct_profiles"],
        "technical_variables": document["technical_variables"],
        "scoring": result["scoring"],
        "structural_missingness": result["structural_missingness"],
        "planned_random_missingness": result["planned_random_missingness"],
        "privacy_exclusions": [
            {
                "variable": item["variable"],
                "classification": item["classification"],
                "reason": item["basis"],
                "final_non_null_count": item["final_non_null_count"],
            }
            for item in result.get("privacy_classifications", [])
        ],
        "privacy_assertions": [
            "No person names, phone numbers, email addresses or real enterprise "
            "identifiers are generated.",
            "Every row carries simulated origin and the confirmed simulation-plan hash.",
            "The dataset is kept separate from real evidence inputs.",
        ],
        "notice": SIMULATION_NOTICE,
    }
    audit_bytes = _json_bytes(audit_document)
    audit_sha256 = sha256_bytes(audit_bytes)

    with project_lock(root, "simulate"):
        next_state = json.loads(json.dumps(state))
        audit_id = registry.next_id(
            "artifact", [item["id"] for item in next_state["artifacts"]]
        )
        audit_path = "artifacts/" + audit_id + "-simulation-audit.json"
        distribution_path = "artifacts/" + audit_id + "-simulation-distributions.csv"
        dataset_entry = registry.register_input(
            next_state,
            project_dir=root,
            relative_path=output_relative,
            kind="dataset",
            origin="simulated",
            row_marker_verified=True,
            simulation_audit_id=audit_id,
            sha256=dataset_sha256,
            bytes_count=len(dataset_bytes),
        )
        dataset_entry["provenance"] = {
            "parent_input_id": None,
            "chain": [],
            "simulation_audit_id": audit_id,
            "simulation_plan_id": plan_id,
            "simulation_plan_sha256": simulation_plan_sha256,
            "quality_plan_id": None,
            "quality_plan_sha256": None,
        }
        registry.register_artifact(
            next_state,
            kind="simulation_audit",
            relative_path=audit_path,
            sha256=audit_sha256,
            bytes_count=len(audit_bytes),
            command="simulate",
            plan_id=plan_id,
            inputs=[{"ref": dataset_entry["id"], "sha256": dataset_sha256}],
            provenance={
                "track": "simulated",
                "origin": "simulated",
                "chain": [dataset_entry["id"]],
            },
        )
        registry.register_artifact(
            next_state,
            kind="simulation_distributions",
            relative_path=distribution_path,
            sha256=sha256_bytes(distribution_bytes),
            bytes_count=len(distribution_bytes),
            command="simulate",
            plan_id=plan_id,
            inputs=[{"ref": dataset_entry["id"], "sha256": dataset_sha256}],
            provenance={
                "track": "simulated",
                "origin": "simulated",
                "chain": [dataset_entry["id"]],
            },
        )
        decision_id = plan.get("decision_id")
        track_result = tracks.register_track(
            next_state,
            root,
            slot="rehearsal",
            dataset_input_id=dataset_entry["id"],
            decision_id=decision_id or "",
            verify=False,
        )
        analysis = next_state["tracks"].get("analysis")
        if analysis is None:
            next_state["tracks"]["analysis"] = dict(next_state["tracks"]["rehearsal"])
            next_state["tracks"]["mode"] = tracks.derive_track_mode(next_state)
        release_class = tracks.derive_release_class(next_state)
        if release_class is not None:
            next_state["release"]["release_class"] = release_class

        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        run_transaction(
            root,
            state,
            [
                FileOp(target=output_relative, content=dataset_bytes),
                FileOp(target=audit_path, content=audit_bytes),
                FileOp(target=distribution_path, content=distribution_bytes),
            ],
            next_state,
            command="simulate",
            metadata={"plan_id": plan_id, "input_id": dataset_entry["id"]},
        )
    return {
        "project_dir": str(root),
        "plan_id": plan_id,
        "input": dataset_entry,
        "output_path": output_relative,
        "output_sha256": dataset_sha256,
        "audit_artifact_id": audit_id,
        "audit_path": audit_path,
        "distribution_path": distribution_path,
        "row_markers": marker_report,
        "ratios": ratios,
        "track": track_result["track"],
        "track_mode": next_state["tracks"]["mode"],
        "release_class": next_state["release"].get("release_class"),
        "audit": audit_document,
    }


def _plan_sha256(state: dict[str, Any], relative_path: str) -> str | None:
    """Return the registered hash of one plan file path."""

    for entry in state["plans"]:
        if entry["path"] == relative_path:
            return str(entry["sha256"])
    return None


def _distribution_frame(rows: list[dict[str, Any]]) -> Any:
    """Build the distribution table frame of one simulation."""

    import pandas as pd

    return pd.DataFrame(
        rows,
        columns=[
            "variable",
            "value",
            "target_proportion",
            "actual_count",
            "actual_proportion",
        ],
    )


SIMULATION_NOTICE = (
    "This project uses simulated data for pipeline rehearsal. The generated records and results "
    "must not be treated as observations about a real population or market."
)
