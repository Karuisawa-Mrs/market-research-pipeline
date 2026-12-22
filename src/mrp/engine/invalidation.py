"""Invalidation graph for the v2 project model (design section 3.4).

The downstream set is computed from the dependency graph, never from a hard
coded list of artifact kinds. fix-batch1 fixed the v1 bug S2-03 by keeping a
kind list; that list still missed newly added kinds. The v2 rule is: an
artifact is invalidated when any artifact it depends on, or any input it
consumes, changes.

Propagation is a reverse topological traversal of the dependency edges:

* an upstream change marks every downstream artifact as invalidated and
  records the root cause;
* a review bound to an invalidated artifact becomes stale;
* a release that was verified or finalized falls back to in_progress;
* invalidated artifacts are kept as history and never deleted.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from mrp.domain.hashing import subject_snapshot_sha256
from mrp.engine.outcomes import ArtifactStatus, release_status_after_invalidation
from mrp.engine.state import utc_now


def dependency_edges(state: dict[str, Any]) -> dict[str, set[str]]:
    """Return the downstream map: artifact id -> artifact ids that depend on it."""

    edges: dict[str, set[str]] = {item["id"]: set() for item in state["artifacts"]}
    for artifact in state["artifacts"]:
        for dependency in artifact["depends_on"]:
            edges.setdefault(dependency, set()).add(artifact["id"])
    return edges


def input_edges(state: dict[str, Any]) -> dict[str, set[str]]:
    """Return the map: input id -> artifact ids that consume the input."""

    edges: dict[str, set[str]] = {item["id"]: set() for item in state["inputs"]}
    for artifact in state["artifacts"]:
        for reference in artifact["inputs"]:
            edges.setdefault(reference["ref"], set()).add(artifact["id"])
    return edges


def downstream_of(state: dict[str, Any], roots: Iterable[str]) -> list[str]:
    """Return every artifact that transitively depends on the roots.

    The traversal follows the reverse topological order of the dependency
    graph, so a result that consumes a report is invalidated before the report
    itself.
    """

    edges = dependency_edges(state)
    root_set = set(roots)
    seen: set[str] = set()
    order: list[str] = []

    def visit(node: str) -> None:
        if node in seen:
            return
        seen.add(node)
        for child in sorted(edges.get(node, ())):
            visit(child)
        order.append(node)

    for root in sorted(root_set):
        visit(root)
    return [item for item in order if item not in root_set]


def artifacts_consuming_input(state: dict[str, Any], input_id: str) -> list[str]:
    """Return the artifacts that consume one input, transitively."""

    edges = input_edges(state)
    direct = sorted(edges.get(input_id, set()))
    return direct + downstream_of(state, direct)


def plan_dependencies(state: dict[str, Any]) -> dict[str, set[str]]:
    """Return the map: plan id -> artifact ids produced from that plan."""

    edges: dict[str, set[str]] = {item["id"]: set() for item in state["plans"]}
    for artifact in state["artifacts"]:
        plan_id = artifact["produced_by"]["plan_id"]
        if plan_id:
            edges.setdefault(plan_id, set()).add(artifact["id"])
    return edges


def invalidate_artifacts(
    state: dict[str, Any],
    roots: Iterable[str],
    *,
    cause: str,
    cause_ref: str | None = None,
    now: str | None = None,
) -> list[dict[str, Any]]:
    """Invalidate the root artifacts and everything downstream of them."""

    stamp = now or utc_now()
    artifacts = {item["id"]: item for item in state["artifacts"]}
    root_set = set(roots)
    affected: list[dict[str, Any]] = []
    for artifact_id in list(root_set) + downstream_of(state, root_set):
        artifact = artifacts.get(artifact_id)
        if artifact is None:
            continue
        if artifact["status"] == ArtifactStatus.INVALIDATED.value:
            continue
        artifact["status"] = ArtifactStatus.INVALIDATED.value
        artifact["invalidated_at"] = stamp
        artifact["invalidated_by"] = {
            "cause": cause,
            "cause_ref": cause_ref,
            "at": stamp,
        }
        affected.append(
            {
                "ref": artifact_id,
                "kind": artifact["kind"],
                "path": artifact["path"],
                "cause": cause,
                "cause_ref": cause_ref,
                "root": artifact_id in root_set,
            }
        )
    return affected


#: Artifacts that certify how a simulated root was generated. They are cited
#: by every derived dataset as provenance evidence, not consumed as results.
PROVENANCE_RECORD_KINDS = frozenset({"simulation_audit"})


def invalidate_downstream_of_inputs(
    state: dict[str, Any],
    input_ids: Iterable[str],
    *,
    cause: str,
    cause_ref: str | None = None,
    now: str | None = None,
) -> list[dict[str, Any]]:
    """Invalidate every result artifact that consumes one of the given inputs.

    Generation audits are provenance records: cleaning the parent or moving
    the analysis track does not rewrite or invalidate the certificate that
    the original simulated draw happened. Derived datasets still point to it.
    """

    roots: list[str] = []
    kinds = {str(item["id"]): str(item.get("kind") or "") for item in state["artifacts"]}
    for input_id in input_ids:
        roots.extend(
            artifact_id
            for artifact_id in artifacts_consuming_input(state, input_id)
            if kinds.get(artifact_id) not in PROVENANCE_RECORD_KINDS
        )
    return invalidate_artifacts(
        state, list(dict.fromkeys(roots)), cause=cause, cause_ref=cause_ref, now=now
    )


def invalidate_downstream_of_plans(
    state: dict[str, Any],
    plan_ids: Iterable[str],
    *,
    cause: str,
    cause_ref: str | None = None,
    now: str | None = None,
) -> list[dict[str, Any]]:
    """Invalidate every artifact produced from one of the given plans."""

    edges = plan_dependencies(state)
    roots: list[str] = []
    for plan_id in plan_ids:
        roots.extend(sorted(edges.get(plan_id, set())))
    return invalidate_artifacts(
        state, list(dict.fromkeys(roots)), cause=cause, cause_ref=cause_ref, now=now
    )


def stale_reviews_for(state: dict[str, Any], invalidated: Iterable[str]) -> list[str]:
    """Mark reviews bound to invalidated artifacts as stale."""

    targets = set(invalidated)
    stale: list[str] = []
    for review in state["reviews"]:
        if review["status"] in ("stale", "superseded"):
            continue
        bound = {item["ref"] for item in review["subject"]["artifacts"]}
        if bound & targets:
            review["status"] = "stale"
            stale.append(review["id"])
    return stale


def stale_reviews_for_snapshot_change(state: dict[str, Any]) -> list[str]:
    """Mark reviews stale when a bound artifact hash no longer matches."""

    artifacts = {item["id"]: item for item in state["artifacts"]}
    stale: list[str] = []
    for review in state["reviews"]:
        if review["status"] in ("stale", "superseded"):
            continue
        entries: list[dict[str, str]] = []
        mismatch = False
        for item in review["subject"]["artifacts"]:
            artifact = artifacts.get(item["ref"])
            if (
                artifact is None
                or artifact["status"]
                in (ArtifactStatus.INVALIDATED.value, ArtifactStatus.SUPERSEDED.value)
                or artifact["sha256"] != item["sha256"]
            ):
                mismatch = True
                break
            entries.append({"ref": item["ref"], "sha256": item["sha256"]})
        if mismatch or subject_snapshot_sha256(entries) != review["subject"]["snapshot_sha256"]:
            review["status"] = "stale"
            stale.append(review["id"])
    return stale


def apply_release_fallback(state: dict[str, Any]) -> str:
    """Roll the release status back when the dependency graph invalidated files."""

    previous = state["release"]["status"]
    state["release"]["status"] = release_status_after_invalidation(previous)
    return previous


def propagate(
    state: dict[str, Any],
    *,
    cause: str,
    cause_ref: str | None = None,
    roots: Iterable[str] = (),
    input_ids: Iterable[str] = (),
    plan_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Run the full invalidation propagation and report what changed."""

    affected = invalidate_artifacts(
        state, roots, cause=cause, cause_ref=cause_ref
    )
    affected.extend(
        invalidate_downstream_of_inputs(state, input_ids, cause=cause, cause_ref=cause_ref)
    )
    affected.extend(
        invalidate_downstream_of_plans(state, plan_ids, cause=cause, cause_ref=cause_ref)
    )
    unique = {item["ref"]: item for item in affected}
    invalidated = list(unique)
    stale = stale_reviews_for(state, invalidated)
    previous_release = apply_release_fallback(state)
    return {
        "invalidated": list(unique.values()),
        "stale_reviews": stale,
        "release_status_before": previous_release,
        "release_status_after": state["release"]["status"],
    }
