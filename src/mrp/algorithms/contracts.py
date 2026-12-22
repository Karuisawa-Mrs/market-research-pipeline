"""Public algorithm result, table and figure descriptor contracts (section 2.3)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from mrp.domain.outcomes import ExecutionStatus, normalize_status


class ContractError(ValueError):
    """Raised when an algorithm result or descriptor violates the public contract."""


RESULT_FIELDS = (
    "status",
    "method_id",
    "method",
    "sample",
    "estimates",
    "diagnostics",
    "tables",
    "figures",
    "warnings",
    "error",
)
SAMPLE_FIELDS = ("n", "denominator", "weighted")
ESTIMATE_FIELDS = ("name", "value", "se", "ci", "p")
TABLE_REQUIRED_FIELDS = ("id", "columns", "rows", "source")
TABLE_OPTIONAL_FIELDS = ("title", "caption", "denominator")
FIGURE_REQUIRED_FIELDS = ("id", "type", "title", "x", "y", "caption", "denominator")
FIGURE_OPTIONAL_FIELDS = ("source",)


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractError(f"{label} must be an object")
    return value


def _non_empty_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{field} must be a non-empty string")
    return value


def _finite_number(value: Any, field: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{field} must be a finite number")
    if not math.isfinite(float(value)):
        raise ContractError(f"{field} must be a finite number")
    return value


def _non_negative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ContractError(f"{field} must be a non-negative integer")
    return value


def _boolean(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise ContractError(f"{field} must be a boolean")
    return value


def _check_keys(
    descriptor: Mapping[str, Any],
    *,
    required: Sequence[str],
    optional: Sequence[str],
    label: str,
) -> None:
    missing = [key for key in required if key not in descriptor]
    if missing:
        raise ContractError(f"{label} is missing required fields: {', '.join(missing)}")
    allowed = set(required) | set(optional)
    unexpected = sorted(set(descriptor) - allowed)
    if unexpected:
        raise ContractError(f"{label} has unexpected fields: {', '.join(unexpected)}")


def make_sample(n: int, denominator: int | None = None, *, weighted: bool = False) -> dict[str, Any]:
    """Build a sample descriptor; denominator defaults to n (unweighted full sample)."""

    n_value = _non_negative_int(n, "sample.n")
    denominator_value = _non_negative_int(n_value if denominator is None else denominator, "sample.denominator")
    return {
        "n": n_value,
        "denominator": denominator_value,
        "weighted": _boolean(weighted, "sample.weighted"),
    }


def validate_sample(sample: Mapping[str, Any]) -> dict[str, Any]:
    descriptor = _require_mapping(sample, "sample")
    _check_keys(
        descriptor,
        required=SAMPLE_FIELDS,
        optional=(),
        label="sample",
    )
    return make_sample(
        descriptor["n"],
        descriptor["denominator"],
        weighted=descriptor["weighted"],
    )


def make_estimate(
    name: str,
    value: int | float,
    *,
    se: int | float | None = None,
    ci: Sequence[int | float] | None = None,
    p: int | float | None = None,
) -> dict[str, Any]:
    """Build a coefficient/estimate descriptor with optional uncertainty fields."""

    name_value = _non_empty_str(name, "estimate.name")
    value_number = _finite_number(value, "estimate.value")
    se_number = None if se is None else _finite_number(se, "estimate.se")
    p_number = None
    if p is not None:
        p_number = _finite_number(p, "estimate.p")
        if not 0.0 <= float(p_number) <= 1.0:
            raise ContractError("estimate.p must be between 0 and 1")
    ci_value: list[int | float] | None = None
    if ci is not None:
        if isinstance(ci, (str, bytes)) or not isinstance(ci, Sequence) or len(ci) != 2:
            raise ContractError("estimate.ci must contain exactly two numbers")
        lower = _finite_number(ci[0], "estimate.ci[0]")
        upper = _finite_number(ci[1], "estimate.ci[1]")
        if float(lower) > float(upper):
            raise ContractError("estimate.ci lower bound must not exceed upper bound")
        ci_value = [lower, upper]
    return {
        "name": name_value,
        "value": value_number,
        "se": se_number,
        "ci": ci_value,
        "p": p_number,
    }


def validate_estimate(estimate: Mapping[str, Any]) -> dict[str, Any]:
    descriptor = _require_mapping(estimate, "estimate")
    _check_keys(
        descriptor,
        required=("name", "value"),
        optional=("se", "ci", "p"),
        label="estimate",
    )
    return make_estimate(
        descriptor["name"],
        descriptor["value"],
        se=descriptor.get("se"),
        ci=descriptor.get("ci"),
        p=descriptor.get("p"),
    )


def _normalize_row(row: Any, width: int, index: int) -> list[Any]:
    if isinstance(row, (str, bytes)) or not isinstance(row, Sequence) or len(row) != width:
        raise ContractError(f"table row {index} must be a sequence of {width} cells")
    cells: list[Any] = []
    for cell in row:
        if cell is None or isinstance(cell, (str, bool)):
            cells.append(cell)
        elif isinstance(cell, (int, float)):
            cells.append(_finite_number(cell, f"table row {index} cell"))
        else:
            raise ContractError(f"table row {index} cells must be JSON scalars")
    return cells


def make_table(
    table_id: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    source: str,
    title: str | None = None,
    caption: str | None = None,
    denominator: int | None = None,
) -> dict[str, Any]:
    """Build a table descriptor with the public id/columns/rows/source fields."""

    identifier = _non_empty_str(table_id, "table.id")
    if isinstance(columns, (str, bytes)) or not isinstance(columns, Sequence) or not columns:
        raise ContractError("table.columns must be a non-empty sequence of strings")
    column_values = [_non_empty_str(column, f"table.columns[{index}]") for index, column in enumerate(columns)]
    if isinstance(rows, (str, bytes)) or not isinstance(rows, Sequence):
        raise ContractError("table.rows must be a sequence of rows")
    row_values = [_normalize_row(row, len(column_values), index) for index, row in enumerate(rows)]
    source_value = _non_empty_str(source, "table.source")
    descriptor: dict[str, Any] = {
        "id": identifier,
        "columns": column_values,
        "rows": row_values,
        "source": source_value,
    }
    if title is not None:
        descriptor["title"] = _non_empty_str(title, "table.title")
    if caption is not None:
        descriptor["caption"] = _non_empty_str(caption, "table.caption")
    if denominator is not None:
        descriptor["denominator"] = _non_negative_int(denominator, "table.denominator")
    return descriptor


def validate_table(table: Mapping[str, Any]) -> dict[str, Any]:
    descriptor = _require_mapping(table, "table")
    _check_keys(
        descriptor,
        required=TABLE_REQUIRED_FIELDS,
        optional=TABLE_OPTIONAL_FIELDS,
        label="table",
    )
    return make_table(
        descriptor["id"],
        descriptor["columns"],
        descriptor["rows"],
        source=descriptor["source"],
        title=descriptor.get("title"),
        caption=descriptor.get("caption"),
        denominator=descriptor.get("denominator"),
    )


def _make_axis(label: Any, unit: Any, axis: str) -> dict[str, str]:
    return {
        "label": _non_empty_str(label, f"figure.{axis}.label"),
        "unit": _non_empty_str(unit, f"figure.{axis}.unit"),
    }


def _validate_axis(axis: Mapping[str, Any], name: str) -> dict[str, str]:
    descriptor = _require_mapping(axis, f"figure.{name}")
    _check_keys(descriptor, required=("label", "unit"), optional=(), label=f"figure.{name}")
    return _make_axis(descriptor["label"], descriptor["unit"], name)


def make_figure(
    figure_id: str,
    figure_type: str,
    title: str,
    *,
    x_label: str,
    x_unit: str,
    y_label: str,
    y_unit: str,
    caption: str,
    denominator: int,
    source: str | None = None,
) -> dict[str, Any]:
    """Build a reader-facing figure descriptor with labels, units and denominator."""

    descriptor: dict[str, Any] = {
        "id": _non_empty_str(figure_id, "figure.id"),
        "type": _non_empty_str(figure_type, "figure.type"),
        "title": _non_empty_str(title, "figure.title"),
        "x": _make_axis(x_label, x_unit, "x"),
        "y": _make_axis(y_label, y_unit, "y"),
        "caption": _non_empty_str(caption, "figure.caption"),
        "denominator": _non_negative_int(denominator, "figure.denominator"),
    }
    if source is not None:
        descriptor["source"] = _non_empty_str(source, "figure.source")
    return descriptor


def validate_figure(figure: Mapping[str, Any]) -> dict[str, Any]:
    descriptor = _require_mapping(figure, "figure")
    _check_keys(
        descriptor,
        required=FIGURE_REQUIRED_FIELDS,
        optional=FIGURE_OPTIONAL_FIELDS,
        label="figure",
    )
    x_axis = _validate_axis(descriptor["x"], "x")
    y_axis = _validate_axis(descriptor["y"], "y")
    return make_figure(
        descriptor["id"],
        descriptor["type"],
        descriptor["title"],
        x_label=x_axis["label"],
        x_unit=x_axis["unit"],
        y_label=y_axis["label"],
        y_unit=y_axis["unit"],
        caption=descriptor["caption"],
        denominator=descriptor["denominator"],
        source=descriptor.get("source"),
    )


def _normalize_error(error: Any, status: str, warnings: list[str]) -> Any:
    if error is None:
        if status == "failed":
            raise ContractError("failed result must carry an error reason")
        if status == "partial" and not warnings:
            raise ContractError("partial result must carry an error or at least one warning")
        return None
    if isinstance(error, str):
        return _non_empty_str(error, "result.error")
    descriptor = _require_mapping(error, "result.error")
    if not descriptor:
        raise ContractError("result.error must not be empty")
    return dict(descriptor)


def _string_list(values: Sequence[Any] | None, field: str) -> list[str]:
    if values is None:
        return []
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ContractError(f"{field} must be a sequence of strings")
    return [str(_non_empty_str(item, f"{field}[{index}]")) for index, item in enumerate(values)]


def make_result(
    method_id: str,
    method: str,
    *,
    status: str | ExecutionStatus = ExecutionStatus.SUCCEEDED,
    sample: Mapping[str, Any] | None = None,
    estimates: Sequence[Mapping[str, Any]] | None = None,
    diagnostics: Mapping[str, Any] | None = None,
    tables: Sequence[Mapping[str, Any]] | None = None,
    figures: Sequence[Mapping[str, Any]] | None = None,
    warnings: Sequence[str] | None = None,
    error: Any = None,
) -> dict[str, Any]:
    """Build a JSON-serializable result contract object (section 2.3)."""

    try:
        status_value = normalize_status(status)
    except ValueError as exc:
        raise ContractError(str(exc)) from exc
    warning_values = _string_list(warnings, "result.warnings")
    if status_value == "succeeded" and error is not None:
        raise ContractError("succeeded result must not carry error")
    error_value = _normalize_error(error, status_value, warning_values)
    diagnostics_value = dict(_require_mapping(diagnostics, "result.diagnostics")) if diagnostics is not None else {}
    return {
        "status": status_value,
        "method_id": _non_empty_str(method_id, "result.method_id"),
        "method": _non_empty_str(method, "result.method"),
        "sample": validate_sample(sample) if sample is not None else make_sample(0),
        "estimates": [validate_estimate(item) for item in (estimates or [])],
        "diagnostics": diagnostics_value,
        "tables": [validate_table(item) for item in (tables or [])],
        "figures": [validate_figure(item) for item in (figures or [])],
        "warnings": warning_values,
        "error": error_value,
    }


def validate_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a full result object and return it in canonical field order."""

    descriptor = _require_mapping(result, "result")
    _check_keys(
        descriptor,
        required=RESULT_FIELDS,
        optional=(),
        label="result",
    )
    return make_result(
        descriptor["method_id"],
        descriptor["method"],
        status=descriptor["status"],
        sample=descriptor["sample"],
        estimates=descriptor["estimates"],
        diagnostics=descriptor["diagnostics"],
        tables=descriptor["tables"],
        figures=descriptor["figures"],
        warnings=descriptor["warnings"],
        error=descriptor["error"],
    )
