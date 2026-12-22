"""Deterministic survey simulation as a pure computation.

Migrated from fix-batch1 "scripts/mrp_core/simulation.py". The generation
logic, the seed handling and the draw order are unchanged, so a v2 simulated
dataset is byte-comparable with the v1 (fix-batch1) dataset for the same plan.

What changes is the boundary: the algorithm layer neither reads nor writes any
project file and never touches state. It returns the generated frame, the
distribution audit and the scoring audit, and the engine materialises them.
"""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import norm

from mrp.algorithms.privacy import INFERRED_SENSITIVE_PATTERN, classify_sensitivity
from mrp.algorithms.questionnaire import apply_construct_scoring
from mrp.domain.errors import ErrorCode, MrpError

SIMULATION_NOTICE = (
    "This project uses simulated data for pipeline rehearsal. The generated records and results "
    "must not be treated as observations about a real population or market."
)
#: Backwards-compatible public name for the conservative default rule. The
#: authoritative per-item classification lives in ``mrp.algorithms.privacy``
#: and honours the questionnaire schema's optional ``sensitive`` flag.
PII_VARIABLE_PATTERN = INFERRED_SENSITIVE_PATTERN


def _error(reason: str, *, object_: str, fix: list[str] | None = None) -> MrpError:
    return MrpError(
        ErrorCode.INVALID_ARGUMENT,
        object=object_,
        reason=reason,
        fix=fix or [],
    )


def _value_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def flatten_questionnaire(
    spec: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Flatten a questionnaire into simulated variables and ordered items."""
    variables: list[dict[str, Any]] = []
    ordered_items: list[dict[str, Any]] = []
    seen_item_ids: set[str] = set()
    seen_variables: set[str] = set()

    for section in spec["sections"]:
        for item in section["items"]:
            item_id = item["id"]
            if item_id in seen_item_ids:
                raise _error(
                    f"Questionnaire item id is duplicated: {item_id}",
                    object_=f"questionnaire item {item_id}",
                )
            seen_item_ids.add(item_id)
            item_variables: list[str] = []
            response_type = item["response_type"]

            if response_type == "matrix":
                rows = item.get("matrix_rows") or []
                if not rows:
                    raise _error(
                        f"Matrix item {item_id} needs matrix_rows",
                        object_=f"questionnaire item {item_id}",
                    )
                if not option_values(item):
                    raise _error(
                        f"Matrix item {item_id} needs options or a scale",
                        object_=f"questionnaire item {item_id}",
                    )
                for row in rows:
                    variable = row["variable"]
                    if variable in seen_variables:
                        raise _error(
                            f"Questionnaire variable is duplicated: {variable}",
                            object_=f"questionnaire variable {variable}",
                        )
                    seen_variables.add(variable)
                    item_variables.append(variable)
                    variables.append(
                        {
                            **item,
                            "variable": variable,
                            "response_type": "likert",
                            "construct": row.get("construct") or item.get("construct"),
                            "matrix_parent": item_id,
                            "text": row["label"],
                        }
                    )
            else:
                variable = item.get("variable")
                if not variable:
                    raise _error(
                        f"Questionnaire item {item_id} needs a variable",
                        object_=f"questionnaire item {item_id}",
                    )
                if variable in seen_variables:
                    raise _error(
                        f"Questionnaire variable is duplicated: {variable}",
                        object_=f"questionnaire variable {variable}",
                    )
                seen_variables.add(variable)
                item_variables.append(variable)
                variables.append(item)

            if response_type in {"single_choice", "multiple_choice"} and not item.get("options"):
                raise _error(
                    f"Choice item {item_id} needs options",
                    object_=f"questionnaire item {item_id}",
                )
            if response_type == "likert" and not option_values(item):
                raise _error(
                    f"Likert item {item_id} needs options or a scale",
                    object_=f"questionnaire item {item_id}",
                )
            if response_type == "numeric":
                numeric = item.get("numeric")
                if not numeric or numeric["maximum"] <= numeric["minimum"]:
                    raise _error(
                        f"Numeric item {item_id} needs a valid numeric range",
                        object_=f"questionnaire item {item_id}",
                    )

            ordered_items.append({"id": item_id, "variables": item_variables, "item": item})

    for position, entry in enumerate(ordered_items):
        for rule in entry["item"].get("routing", []):
            if rule["action"] == "skip_to":
                target = rule.get("target_item_id")
                targets = {item["id"]: index for index, item in enumerate(ordered_items)}
                if target not in targets:
                    raise _error(
                        f"Routing target does not exist: {target}",
                        object_=f"questionnaire item {entry['id']}",
                    )
                if targets[target] <= position:
                    raise _error(
                        f"Routing target must follow {entry['id']}: {target}",
                        object_=f"questionnaire item {entry['id']}",
                    )
    return variables, ordered_items


def option_values(item: dict[str, Any]) -> list[Any]:
    """Return the allowed answer values of an item."""
    if item.get("options"):
        return [option["value"] for option in item["options"]]
    scale = item.get("scale")
    if scale:
        return list(range(scale["minimum"], scale["maximum"] + 1))
    return []


def _probabilities(entries: list[dict[str, Any]], context: str) -> tuple[list[Any], np.ndarray]:
    values = [entry["value"] for entry in entries]
    probabilities = np.asarray([entry["proportion"] for entry in entries], dtype=float)
    if not np.isclose(probabilities.sum(), 1.0, atol=1e-8):
        raise _error(
            f"{context} proportions must sum to 1.0",
            object_=context,
        )
    if len({_value_key(value) for value in values}) != len(values):
        raise _error(
            f"{context} repeats a value",
            object_=context,
        )
    return values, probabilities


def _largest_remainder_sample(
    values: list[Any], probabilities: np.ndarray, size: int, rng: np.random.Generator
) -> np.ndarray:
    """Draw a fixed-size sample whose proportions follow the largest-remainder rule."""
    expected = probabilities * size
    counts = np.floor(expected).astype(int)
    remainder = size - int(counts.sum())
    if remainder:
        order = np.argsort(-(expected - counts), kind="stable")
        counts[order[:remainder]] += 1
    result = np.asarray(
        [value for value, count in zip(values, counts, strict=True) for _ in range(int(count))],
        dtype=object,
    )
    rng.shuffle(result)
    return result


def _centered_probabilities(size: int) -> np.ndarray:
    """Symmetric Likert probabilities centred on the scale midpoint."""
    midpoint = (size - 1) / 2
    weights = np.asarray([size - abs(index - midpoint) for index in range(size)], dtype=float)
    return weights / weights.sum()


def _simulate_variable(
    item: dict[str, Any],
    size: int,
    rng: np.random.Generator,
    text_policy: str,
    *,
    excluded: bool = False,
) -> np.ndarray:
    """Generate one questionnaire variable with the neutral default distribution."""
    if excluded:
        return np.asarray([pd.NA] * size, dtype=object)
    response_type = item["response_type"]
    if response_type in {"single_choice", "likert"}:
        values = option_values(item)
        probabilities = (
            _centered_probabilities(len(values))
            if response_type == "likert"
            else np.repeat(1 / len(values), len(values))
        )
        return rng.choice(np.asarray(values, dtype=object), size=size, p=probabilities)
    if response_type == "multiple_choice":
        values = option_values(item)
        generated = []
        maximum = min(2, len(values))
        for _ in range(size):
            count = int(rng.integers(1, maximum + 1))
            selection = rng.choice(np.asarray(values, dtype=object), size=count, replace=False)
            generated.append(";".join(str(value) for value in selection))
        return np.asarray(generated, dtype=object)
    if response_type == "numeric":
        numeric = item["numeric"]
        minimum = float(numeric["minimum"])
        maximum = float(numeric["maximum"])
        midpoint = (minimum + maximum) / 2
        standard_deviation = max((maximum - minimum) / 6, np.finfo(float).eps)
        values = np.clip(rng.normal(midpoint, standard_deviation, size), minimum, maximum)
        return np.rint(values).astype(int) if numeric["integer"] else np.round(values, 4)
    if response_type == "text":
        if text_policy == "blank":
            return np.asarray([pd.NA] * size, dtype=object)
        return np.asarray([f"SIMULATED_RESPONSE_{index + 1:04d}" for index in range(size)])
    raise _error(
        f"Unsupported response type for simulation: {response_type}",
        object_=f"questionnaire variable {item.get('variable')}",
    )


def _simulate_constructs(
    frame: pd.DataFrame,
    variables: dict[str, dict[str, Any]],
    profiles: list[dict[str, Any]],
    key_variables: set[str],
    rng: np.random.Generator,
) -> list[dict[str, Any]]:
    """Give construct items the requested pairwise correlation."""
    audit = []
    used: set[str] = set()
    for profile in profiles:
        names = profile["variables"]
        overlap = used.intersection(names)
        if overlap:
            raise _error(
                f"Construct profiles repeat variables: {', '.join(sorted(overlap))}",
                object_="simulation construct_profiles",
            )
        if key_variables.intersection(names):
            raise _error(
                "A key-distribution variable cannot also be generated as a construct item",
                object_="simulation construct_profiles",
            )
        missing = [name for name in names if name not in variables]
        if missing:
            raise _error(
                f"Construct profile references missing variables: {', '.join(missing)}",
                object_="simulation construct_profiles",
            )
        for name in names:
            if variables[name]["response_type"] != "likert":
                raise _error(
                    f"Construct variable must be Likert or matrix-Likert: {name}",
                    object_=f"simulation construct variable {name}",
                )

        target = float(profile["correlation"])
        loading = math.sqrt(target)
        latent = rng.normal(size=len(frame))
        for name in names:
            item = variables[name]
            values = option_values(item)
            probabilities = _centered_probabilities(len(values))
            thresholds = norm.ppf(np.cumsum(probabilities)[:-1])
            score = loading * latent + math.sqrt(max(1 - loading**2, 0)) * rng.normal(
                size=len(frame)
            )
            categories = np.digitize(score, thresholds)
            frame[name] = [values[index] for index in categories]
        numeric = frame[names].apply(pd.to_numeric, errors="coerce")
        correlation = numeric.corr().to_numpy()
        upper = correlation[np.triu_indices_from(correlation, k=1)]
        audit.append(
            {
                "name": profile["name"],
                "variables": names,
                "target_correlation": target,
                "realized_mean_pairwise_correlation": (
                    float(np.nanmean(upper)) if len(upper) else None
                ),
            }
        )
        used.update(names)
    return audit


def _condition(series: pd.Series, rule: dict[str, Any]) -> pd.Series:
    """Evaluate one routing condition."""
    operator = rule["operator"]
    value = rule["value"]
    if operator == "equals":
        return series == value
    if operator == "not_equals":
        return series != value
    if operator == "in":
        values = value if isinstance(value, list) else [value]
        return series.isin(values)
    raise _error(
        f"Unsupported routing operator: {operator}",
        object_="questionnaire routing",
    )


def _apply_routing(
    frame: pd.DataFrame, ordered_items: list[dict[str, Any]]
) -> dict[str, int]:
    """Blank out skipped items and report how many cells each rule removed."""
    positions = {entry["id"]: index for index, entry in enumerate(ordered_items)}
    structural: dict[str, int] = {}
    for position, entry in enumerate(ordered_items):
        item = entry["item"]
        rules = item.get("routing", [])
        if not rules:
            continue
        if len(entry["variables"]) != 1:
            raise _error(
                f"Routing source must have one variable: {entry['id']}",
                object_=f"questionnaire item {entry['id']}",
            )
        source = entry["variables"][0]
        for rule in rules:
            mask = _condition(frame[source], rule)
            stop = len(ordered_items)
            if rule["action"] == "skip_to":
                stop = positions[rule["target_item_id"]]
            targets = [
                variable
                for later in ordered_items[position + 1 : stop]
                for variable in later["variables"]
            ]
            for target in targets:
                before = int(frame.loc[mask, target].isna().sum())
                frame.loc[mask, target] = pd.NA
                after = int(frame.loc[mask, target].isna().sum())
                structural[target] = structural.get(target, 0) + after - before
    return structural


def _apply_missingness(
    frame: pd.DataFrame,
    entries: list[dict[str, Any]],
    variables: set[str],
    rng: np.random.Generator,
) -> dict[str, int]:
    """Inject the confirmed random missingness and report the counts."""
    audit: dict[str, int] = {}
    for entry in entries:
        variable = entry["variable"]
        if variable not in variables:
            raise _error(
                f"Missingness plan references missing variable: {variable}",
                object_="simulation missingness",
            )
        eligible = frame.index[frame[variable].notna()].to_numpy()
        count = int(round(float(entry["rate"]) * len(eligible)))
        if count:
            selected = rng.choice(eligible, size=count, replace=False)
            frame.loc[selected, variable] = pd.NA
        audit[variable] = count
    return audit


def _distribution_audit(
    frame: pd.DataFrame, distributions: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compare realised key distributions with the confirmed targets."""
    audit = []
    rows = []
    for distribution in distributions:
        variable = distribution["variable"]
        values, probabilities = _probabilities(
            distribution["probabilities"], f"Key distribution for {variable}"
        )
        if variable not in frame:
            raise _error(
                f"Key distribution references missing variable: {variable}",
                object_="simulation key_distributions",
            )
        actual = frame[variable].value_counts(dropna=False)
        details = []
        for value, target in zip(values, probabilities, strict=True):
            count = int(actual.get(value, 0))
            proportion = count / len(frame) if len(frame) else 0
            item = {
                "value": value,
                "target_proportion": float(target),
                "actual_count": count,
                "actual_proportion": proportion,
            }
            details.append(item)
            rows.append({"variable": variable, **item})
        audit.append({"variable": variable, "values": details})
    return audit, rows


def simulate_responses(
    plan: dict[str, Any],
    questionnaire: dict[str, Any],
    sampling: dict[str, Any],
    *,
    simulation_plan_sha256: str,
) -> dict[str, Any]:
    """Generate a deterministic simulated dataset and its audit payloads.

    The returned mapping carries the frame, the key distribution audit, the
    distribution table rows, the construct audit, the scoring audit and the
    structural and random missingness counts. Nothing is written to disk.
    """
    if plan.get("planned_sample_size") != sampling.get("planned_sample_size"):
        raise _error(
            "Simulation planned_sample_size must match the sampling plan",
            object_="simulation plan planned_sample_size",
            fix=["让模拟计划与抽样计划的 planned_sample_size 保持一致。"],
        )
    generated_n = math.ceil(plan["planned_sample_size"] * plan["coverage_ratio"])
    if generated_n < plan["minimum_runnable_n"]:
        raise _error(
            "Confirmed simulation ratio produces "
            f"{generated_n} rows, below minimum_runnable_n={plan['minimum_runnable_n']}. "
            "Increase the ratio or confirm a smaller method set; the runtime will not enlarge it.",
            object_="simulation plan coverage_ratio",
            fix=["提高 coverage_ratio，或在门记录中确认更小的方法集合。"],
        )

    variable_items, ordered_items = flatten_questionnaire(questionnaire)
    variables = {item["variable"]: item for item in variable_items}
    privacy = {}
    for name, item in variables.items():
        explicit = item.get("sensitive") if isinstance(item.get("sensitive"), bool) else None
        verdict = classify_sensitivity(name, explicit)
        if verdict["conflict"]:
            raise _error(
                f"Variable {name} is protected but declared sensitive=false: {verdict['conflict']}",
                object_=f"questionnaire variable {name}",
                fix=["Remove sensitive=false for an unambiguous personal identifier", "Use a non-identifying construct name"],
            )
        privacy[name] = verdict
    excluded = {name for name, verdict in privacy.items() if verdict["excluded"]}
    rng = np.random.default_rng(plan["seed"])
    key_distributions = {entry["variable"]: entry for entry in plan["key_distributions"]}
    unknown_key = set(key_distributions) - set(variables)
    if unknown_key:
        raise _error(
            f"Key distributions reference missing variables: {', '.join(sorted(unknown_key))}",
            object_="simulation key_distributions",
        )
    pii_keys = sorted(name for name in key_distributions if name in excluded)
    if pii_keys:
        raise _error(
            "Key distributions cannot generate excluded sensitive variables: "
            + ", ".join(pii_keys),
            object_="simulation key_distributions",
        )
    construct_sensitive = sorted(
        {
            str(name)
            for profile in plan["construct_profiles"]
            for name in profile["variables"]
            if name in excluded
        }
    )
    if construct_sensitive:
        raise _error(
            "Construct profiles cannot generate excluded sensitive variables: "
            + ", ".join(construct_sensitive),
            object_="simulation construct_profiles",
            fix=["Remove these variables from construct_profiles; they remain missing by design"],
        )

    generated: dict[str, Any] = {}
    for name, item in variables.items():
        if name in excluded:
            generated[name] = np.asarray([pd.NA] * generated_n, dtype=object)
            continue
        distribution = key_distributions.get(name)
        if distribution:
            values, probabilities = _probabilities(
                distribution["probabilities"], f"Key distribution for {name}"
            )
            allowed = {_value_key(value) for value in option_values(item)}
            if allowed and not {_value_key(value) for value in values}.issubset(allowed):
                raise _error(
                    f"Key distribution for {name} contains an invalid option",
                    object_=f"simulation key distribution {name}",
                )
            generated[name] = _largest_remainder_sample(values, probabilities, generated_n, rng)
        else:
            generated[name] = _simulate_variable(item, generated_n, rng, plan["text_policy"])

    for technical in plan["technical_variables"]:
        name = technical["variable"]
        if (
            name in generated
            or name.startswith("_")
            or name in excluded
            or classify_sensitivity(name, None)["excluded"]
        ):
            raise _error(
                f"Technical variable conflicts with a protected column: {name}",
                object_=f"simulation technical variable {name}",
            )
        minimum = float(technical["minimum"])
        maximum = float(technical["maximum"])
        if maximum <= minimum:
            raise _error(
                f"Technical variable {name} needs maximum > minimum",
                object_=f"simulation technical variable {name}",
            )
        values = rng.uniform(minimum, maximum, generated_n)
        generated[name] = (
            np.rint(values).astype(int)
            if technical["integer"]
            else np.round(values, int(technical["decimals"]))
        )

    frame = pd.DataFrame(generated)
    construct_audit = _simulate_constructs(
        frame, variables, plan["construct_profiles"], set(key_distributions), rng
    )
    structural_missing = _apply_routing(frame, ordered_items)
    random_missing = _apply_missingness(frame, plan["missingness"], set(variables), rng)
    frame, scoring_audit = apply_construct_scoring(
        frame, questionnaire["scoring"], variables
    )
    # Final invariant: no generation stage (including future ones) may leave a
    # value in a variable classified as excluded/sensitive.
    for name in sorted(excluded):
        if frame[name].notna().any():
            frame[name] = pd.Series([pd.NA] * len(frame), index=frame.index, dtype=object)
        if int(frame[name].notna().sum()) != 0:
            raise _error(
                f"Excluded sensitive variable is not fully missing after generation: {name}",
                object_=f"simulation privacy variable {name}",
            )

    frame.insert(0, "_response_id", [f"SIM-{index + 1:05d}" for index in range(len(frame))])
    frame.insert(1, "_data_origin", "simulated")
    frame.insert(2, "_simulation_plan_sha256", simulation_plan_sha256)

    distribution_audit, distribution_rows = _distribution_audit(
        frame, plan["key_distributions"]
    )
    return {
        "frame": frame,
        "generated_row_count": generated_n,
        "key_distributions": distribution_audit,
        "distribution_rows": distribution_rows,
        "construct_profiles": construct_audit,
        "scoring": scoring_audit,
        "structural_missingness": structural_missing,
        "planned_random_missingness": random_missing,
        "pii_excluded_variables": sorted(excluded),
        "privacy_classifications": [
            {
                "variable": name,
                "classification": privacy[name]["classification"],
                "basis": privacy[name]["basis"],
                "final_non_null_count": int(frame[name].notna().sum()),
            }
            for name in sorted(excluded)
        ],
        "seed": plan["seed"],
    }