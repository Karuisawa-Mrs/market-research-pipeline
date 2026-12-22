"""Shared questionnaire semantics: validation and reverse-aware scoring.

Migrated from fix-batch1 "scripts/mrp_core/questionnaire.py" (S1-07, S1-08).
This module is the single semantic validator shared by simulation and by the
render layer, so a questionnaire that passes JSON Schema but misses a
conditional field is rejected with an actionable error object instead of a
KeyError during rendering.

The v1 hard-coded wording about the file "plans/questionnaire-spec.json" is
gone: the object is now the offending plan item, and the fix points at the
v2 "mrp plan submit" command.
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from mrp.domain.errors import ErrorCode, MrpError

RESPONSE_TYPES = {
    "single_choice",
    "multiple_choice",
    "likert",
    "matrix",
    "numeric",
    "text",
}


def _value_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _error(
    message: str,
    *,
    object_: str,
    fix: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> MrpError:
    return MrpError(
        ErrorCode.QUESTIONNAIRE_INVALID,
        object=object_,
        reason=f"问卷规格校验失败：{message}",
        fix=fix
        or [
            "修正问卷规格中的上述条目，重新提交计划后再执行渲染或模拟。",
        ],
        details=details,
    )


def option_values(item: dict[str, Any]) -> list[Any]:
    """Return the allowed answer values of an item (options first, then scale)."""
    options = item.get("options")
    if options:
        return [option.get("value") for option in options]
    scale = item.get("scale")
    if isinstance(scale, dict) and "minimum" in scale and "maximum" in scale:
        return list(range(scale["minimum"], scale["maximum"] + 1))
    return []


def _validate_options(item_id: str, item: dict[str, Any]) -> None:
    options = item.get("options")
    if options is None:
        return
    if not isinstance(options, list) or len(options) < 2:
        raise _error(
            f"item {item_id} options must be a list with at least two choices",
            object_=f"questionnaire item {item_id}",
        )
    seen = set()
    for option in options:
        if not isinstance(option, dict) or "value" not in option:
            raise _error(
                f"item {item_id} has an option without a value",
                object_=f"questionnaire item {item_id}",
            )
        label = option.get("label")
        if not isinstance(label, str) or not label.strip():
            raise _error(
                f"item {item_id} has an option without a non-empty label",
                object_=f"questionnaire item {item_id}",
            )
        key = _value_key(option["value"])
        if key in seen:
            raise _error(
                f"item {item_id} repeats option value {option['value']!r}",
                object_=f"questionnaire item {item_id}",
            )
        seen.add(key)


def _validate_scale(item_id: str, item: dict[str, Any]) -> None:
    scale = item.get("scale")
    if scale is None:
        return
    if not isinstance(scale, dict):
        raise _error(
            f"item {item_id} scale must be an object with minimum and maximum",
            object_=f"questionnaire item {item_id}",
        )
    minimum, maximum = scale.get("minimum"), scale.get("maximum")
    if not isinstance(minimum, int) or not isinstance(maximum, int):
        raise _error(
            f"item {item_id} scale needs integer minimum and maximum",
            object_=f"questionnaire item {item_id}",
        )
    if maximum <= minimum:
        raise _error(
            f"item {item_id} scale maximum ({maximum}) must be greater than minimum ({minimum})",
            object_=f"questionnaire item {item_id}",
        )


def _validate_routing_values(
    item_id: str, item: dict[str, Any], rule: dict[str, Any]
) -> None:
    allowed = option_values(item)
    if not allowed:
        return
    value = rule.get("value")
    candidates = value if isinstance(value, list) else [value]
    allowed_keys = {_value_key(entry) for entry in allowed}
    invalid = [entry for entry in candidates if _value_key(entry) not in allowed_keys]
    if invalid:
        raise _error(
            f"item {item_id} routing references value(s) not in its options or scale: "
            f"{invalid}",
            object_=f"questionnaire item {item_id}",
        )


def validate_questionnaire_spec(spec: dict[str, Any]) -> None:
    """Validate the semantic requirements needed by rendering and simulation.

    JSON Schema describes structure; this validator guarantees every field the
    renderers index exists with a usable value and reports the item and the fix.
    """
    sections = spec.get("sections")
    if not isinstance(sections, list) or not sections:
        raise _error(
            "sections must contain at least one section with items",
            object_="questionnaire sections",
        )

    seen_item_ids: set[str] = set()
    seen_variables: set[str] = set()
    ordered: list[tuple[str, list[str], dict[str, Any]]] = []

    for section_index, section in enumerate(sections):
        if not isinstance(section, dict):
            raise _error(
                f"section at index {section_index} must be an object",
                object_=f"questionnaire section #{section_index}",
            )
        section_id = section.get("id") or f"#{section_index}"
        title = section.get("title")
        if not isinstance(title, str) or not title.strip():
            raise _error(
                f"section {section_id} needs a non-empty title",
                object_=f"questionnaire section {section_id}",
            )
        items = section.get("items")
        if not isinstance(items, list) or not items:
            raise _error(
                f"section {section_id} must contain at least one item",
                object_=f"questionnaire section {section_id}",
            )

        for item in items:
            if not isinstance(item, dict):
                raise _error(
                    f"section {section_id} contains an item that is not an object",
                    object_=f"questionnaire section {section_id}",
                )
            item_id = item.get("id")
            if not isinstance(item_id, str) or not item_id.strip():
                raise _error(
                    f"section {section_id} has an item without a non-empty string id",
                    object_=f"questionnaire section {section_id}",
                )
            if item_id in seen_item_ids:
                raise _error(
                    f"questionnaire item id is duplicated: {item_id}",
                    object_=f"questionnaire item {item_id}",
                )
            seen_item_ids.add(item_id)
            text = item.get("text")
            if not isinstance(text, str) or not text.strip():
                raise _error(
                    f"item {item_id} needs non-empty question text",
                    object_=f"questionnaire item {item_id}",
                )
            if not isinstance(item.get("required"), bool):
                raise _error(
                    f"item {item_id} needs required=true or required=false",
                    object_=f"questionnaire item {item_id}",
                )
            response_type = item.get("response_type")
            if response_type not in RESPONSE_TYPES:
                raise _error(
                    f"item {item_id} has unsupported response_type {response_type!r}; "
                    f"use one of {sorted(RESPONSE_TYPES)}",
                    object_=f"questionnaire item {item_id}",
                )
            _validate_options(item_id, item)
            _validate_scale(item_id, item)

            item_variables: list[str] = []
            if response_type == "matrix":
                rows = item.get("matrix_rows")
                if not isinstance(rows, list) or not rows:
                    raise _error(
                        f"matrix item {item_id} needs matrix_rows with at least one row",
                        object_=f"questionnaire item {item_id}",
                    )
                if not option_values(item):
                    raise _error(
                        f"matrix item {item_id} needs options or a scale",
                        object_=f"questionnaire item {item_id}",
                    )
                for row in rows:
                    if not isinstance(row, dict):
                        raise _error(
                            f"matrix item {item_id} has a row that is not an object",
                            object_=f"questionnaire item {item_id}",
                        )
                    variable = row.get("variable")
                    if not isinstance(variable, str) or not variable.strip():
                        raise _error(
                            f"matrix item {item_id} has a row without a non-empty variable",
                            object_=f"questionnaire item {item_id}",
                        )
                    if variable in seen_variables:
                        raise _error(
                            f"questionnaire variable is duplicated: {variable}",
                            object_=f"questionnaire variable {variable}",
                        )
                    seen_variables.add(variable)
                    label = row.get("label")
                    if not isinstance(label, str) or not label.strip():
                        raise _error(
                            f"matrix item {item_id} row {variable} needs a non-empty label",
                            object_=f"questionnaire item {item_id} row {variable}",
                        )
                    item_variables.append(variable)
            else:
                variable = item.get("variable")
                if not isinstance(variable, str) or not variable.strip():
                    raise _error(
                        f"{response_type} item {item_id} needs a non-empty variable name",
                        object_=f"questionnaire item {item_id}",
                    )
                if variable in seen_variables:
                    raise _error(
                        f"questionnaire variable is duplicated: {variable}",
                        object_=f"questionnaire variable {variable}",
                    )
                seen_variables.add(variable)
                item_variables.append(variable)

            if response_type in {"single_choice", "multiple_choice"} and not item.get(
                "options"
            ):
                raise _error(
                    f"{response_type} item {item_id} needs at least two options",
                    object_=f"questionnaire item {item_id}",
                )
            if response_type == "likert" and not option_values(item):
                raise _error(
                    f"likert item {item_id} needs options or a scale",
                    object_=f"questionnaire item {item_id}",
                )
            if response_type == "numeric":
                numeric = item.get("numeric")
                if not isinstance(numeric, dict):
                    raise _error(
                        f"numeric item {item_id} needs a numeric range object",
                        object_=f"questionnaire item {item_id}",
                    )
                minimum, maximum = numeric.get("minimum"), numeric.get("maximum")
                if (
                    not isinstance(minimum, (int, float))
                    or not isinstance(maximum, (int, float))
                    or maximum <= minimum
                ):
                    raise _error(
                        f"numeric item {item_id} needs numeric.minimum < numeric.maximum",
                        object_=f"questionnaire item {item_id}",
                    )
                if not isinstance(numeric.get("integer"), bool):
                    raise _error(
                        f"numeric item {item_id} needs numeric.integer true or false",
                        object_=f"questionnaire item {item_id}",
                    )

            routing = item.get("routing") or []
            if not isinstance(routing, list):
                raise _error(
                    f"item {item_id} routing must be a list",
                    object_=f"questionnaire item {item_id}",
                )
            if routing and len(item_variables) != 1:
                raise _error(
                    f"routing source item {item_id} must have exactly one variable; "
                    "move routing to a single-response item",
                    object_=f"questionnaire item {item_id}",
                )
            for rule in routing:
                if not isinstance(rule, dict):
                    raise _error(
                        f"item {item_id} has a routing rule that is not an object",
                        object_=f"questionnaire item {item_id}",
                    )
                if rule.get("operator") not in {"equals", "not_equals", "in"}:
                    raise _error(
                        f"item {item_id} routing has unsupported operator "
                        f"{rule.get('operator')!r}",
                        object_=f"questionnaire item {item_id}",
                    )
                if "value" not in rule:
                    raise _error(
                        f"item {item_id} routing needs a value",
                        object_=f"questionnaire item {item_id}",
                    )
                action = rule.get("action")
                if action not in {"skip_to", "end"}:
                    raise _error(
                        f"item {item_id} routing has unsupported action {action!r}",
                        object_=f"questionnaire item {item_id}",
                    )
                if action == "skip_to":
                    target = rule.get("target_item_id")
                    if not isinstance(target, str) or not target.strip():
                        raise _error(
                            f"item {item_id} routing action skip_to needs a non-empty "
                            "target_item_id",
                            object_=f"questionnaire item {item_id}",
                        )
                _validate_routing_values(item_id, item, rule)

            ordered.append((item_id, item_variables, item))

    positions = {item_id: index for index, (item_id, _, _) in enumerate(ordered)}
    for index, (item_id, _, item) in enumerate(ordered):
        for rule in item.get("routing") or []:
            if rule.get("action") != "skip_to":
                continue
            target = rule["target_item_id"]
            if target not in positions:
                raise _error(
                    f"item {item_id} routing target does not exist: {target}",
                    object_=f"questionnaire item {item_id}",
                )
            if positions[target] <= index:
                raise _error(
                    f"routing target must follow item {item_id}: {target}",
                    object_=f"questionnaire item {item_id}",
                )

    scoring = spec.get("scoring")
    if scoring is not None and not isinstance(scoring, list):
        raise _error(
            "scoring must be a list",
            object_="questionnaire scoring",
        )
    for rule in scoring or []:
        if not isinstance(rule, dict):
            raise _error(
                "scoring rule must be an object",
                object_="questionnaire scoring",
            )
        variable = rule.get("variable")
        if not isinstance(variable, str) or not variable.strip():
            raise _error(
                "scoring rule needs a non-empty variable name",
                object_="questionnaire scoring",
            )
        if rule.get("method") not in {"mean", "sum"}:
            raise _error(
                f"scoring rule for {variable} has unsupported method {rule.get('method')!r}",
                object_=f"questionnaire scoring {variable}",
            )
        sources = rule.get("source_variables")
        if not isinstance(sources, list) or len(sources) < 2:
            raise _error(
                f"scoring rule for {variable} needs at least two source_variables",
                object_=f"questionnaire scoring {variable}",
            )
        missing = [name for name in sources if not isinstance(name, str) or name not in seen_variables]
        if missing:
            raise _error(
                f"scoring rule for {variable} references missing variables: "
                f"{', '.join(str(name) for name in missing)}",
                object_=f"questionnaire scoring {variable}",
            )
        if len(set(sources)) != len(sources):
            raise _error(
                f"scoring rule for {variable} repeats a source variable",
                object_=f"questionnaire scoring {variable}",
            )
        minimum_answered = rule.get("minimum_answered")
        if (
            not isinstance(minimum_answered, int)
            or minimum_answered < 1
            or minimum_answered > len(sources)
        ):
            raise _error(
                f"scoring rule for {variable} needs minimum_answered between 1 and "
                f"{len(sources)}",
                object_=f"questionnaire scoring {variable}",
            )


    from mrp.algorithms.privacy import classify_sensitivity

    for section in sections:
        for item in section["items"]:
            names = (
                [str(row["variable"]) for row in item.get("matrix_rows") or []]
                if item.get("response_type") == "matrix"
                else ([str(item["variable"])] if item.get("variable") else [])
            )
            explicit = item.get("sensitive") if isinstance(item.get("sensitive"), bool) else None
            for name in names:
                verdict = classify_sensitivity(name, explicit)
                if verdict["conflict"]:
                    raise _error(
                        f"item {item.get('id')} declares protected identifier {name} as sensitive=false",
                        object_=f"questionnaire variable {name}",
                        fix=["Remove sensitive=false for unambiguous personal identifiers"],
                    )


def scale_bounds(item: dict[str, Any], variable: str) -> tuple[float, float]:
    """Return the numeric scale bounds used to reverse-score an item."""
    scale = item.get("scale")
    if isinstance(scale, dict):
        minimum, maximum = scale.get("minimum"), scale.get("maximum")
        if (
            isinstance(minimum, (int, float))
            and isinstance(maximum, (int, float))
            and maximum > minimum
        ):
            return float(minimum), float(maximum)
    options = item.get("options") or []
    numeric_values = []
    for option in options:
        if isinstance(option, dict):
            value = option.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                numeric_values.append(float(value))
    if numeric_values and max(numeric_values) > min(numeric_values):
        return min(numeric_values), max(numeric_values)
    raise _error(
        f"reverse_scored variable {variable} needs a numeric scale "
        "(minimum < maximum) or numeric option values to reverse-score",
        object_=f"questionnaire variable {variable}",
    )


def reverse_score_series(
    series: pd.Series, item: dict[str, Any], variable: str
) -> tuple[pd.Series, dict[str, Any]]:
    """Reverse-score one item series as minimum + maximum - x."""
    minimum, maximum = scale_bounds(item, variable)
    numeric = pd.to_numeric(series, errors="coerce")
    reversed_values = minimum + maximum - numeric
    details = {
        "variable": variable,
        "minimum": minimum,
        "maximum": maximum,
        "formula": "minimum + maximum - x",
    }
    return reversed_values, details


def apply_construct_scoring(
    frame: pd.DataFrame,
    scoring: list[dict[str, Any]],
    variables: dict[str, dict[str, Any]],
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Derive construct scores while honoring per-item reverse_scored metadata."""
    scored = frame.copy()
    audit: list[dict[str, Any]] = []
    for rule in scoring:
        variable = rule["variable"]
        if variable in scored.columns:
            raise _error(
                f"Scored variable duplicates a questionnaire variable: {variable}",
                object_=f"questionnaire scoring {variable}",
            )
        source_variables = rule["source_variables"]
        missing = [name for name in source_variables if name not in scored.columns]
        if missing:
            raise _error(
                f"Scoring rule for {variable} references missing variables: "
                f"{', '.join(missing)}",
                object_=f"questionnaire scoring {variable}",
            )
        minimum = int(rule["minimum_answered"])
        if minimum > len(source_variables):
            raise _error(
                f"Scoring minimum_answered is too large for {variable}",
                object_=f"questionnaire scoring {variable}",
            )
        numeric = pd.DataFrame(index=scored.index)
        reversed_details = []
        for source in source_variables:
            item = variables.get(source, {})
            series = pd.to_numeric(scored[source], errors="coerce")
            if item.get("reverse_scored"):
                series, details = reverse_score_series(series, item, source)
                reversed_details.append(details)
            numeric[source] = series
        if rule["method"] == "mean":
            values = numeric.mean(axis=1, skipna=True)
        else:
            values = numeric.sum(axis=1, min_count=minimum)
        values[numeric.notna().sum(axis=1) < minimum] = np.nan
        scored[variable] = values.round(4)
        audit.append(
            {
                "variable": variable,
                "method": rule["method"],
                "source_variables": source_variables,
                "minimum_answered": minimum,
                "reverse_scored": reversed_details,
                "nonmissing_count": int(scored[variable].notna().sum()),
            }
        )
    return scored, audit