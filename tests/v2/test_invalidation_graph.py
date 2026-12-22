"""Invalidation propagation tests (design section 3.4, problem S2-03).

The downstream set is computed from the dependency graph, so the test builds a
chain that spans analysis results, report source, DOCX, manifest and the
review bound to it. No artifact kind list takes part in the decision.
"""

from __future__ import annotations

import unittest

from mrp.domain.hashing import subject_snapshot_sha256
from mrp.engine import invalidation
from mrp.engine.state import empty_state
from tests.v2.engine_helpers import artifact_entry, input_entry, review_entry


def build_state() -> dict:
    state = empty_state("失效测试", "full-survey")
    state["inputs"].append(input_entry("IN-001"))
    state["artifacts"].append(
        artifact_entry(
            "AR-001",
            kind="analysis_results",
            path="artifacts/analysis/results.json",
            inputs=[{"ref": "IN-001", "sha256": "a" * 64}],
        )
    )
    state["artifacts"].append(
        artifact_entry(
            "AR-002",
            kind="report_markdown",
            path="artifacts/report/source.md",
            depends_on=["AR-001"],
        )
    )
    state["artifacts"].append(
        artifact_entry(
            "AR-003",
            kind="report_docx",
            path="deliverables/report.docx",
            depends_on=["AR-002"],
        )
    )
    state["artifacts"].append(
        artifact_entry(
            "AR-004",
            kind="artifact_manifest",
            path="deliverables/manifest.json",
            depends_on=["AR-003"],
        )
    )
    state["artifacts"].append(
        artifact_entry(
            "AR-005",
            kind="layout_report",
            path="artifacts/layout/report.json",
            depends_on=["AR-003"],
        )
    )
    snapshot = subject_snapshot_sha256([{"ref": "AR-003", "sha256": "0" * 64}])
    state["reviews"].append(
        review_entry(
            "RV-001",
            artifacts=[{"ref": "AR-003", "sha256": "0" * 64}],
            snapshot_sha256=snapshot,
        )
    )
    state["release"]["status"] = "verified"
    state["release"]["primary_deliverable_ids"] = ["AR-003"]
    return state


class InvalidationPropagationTests(unittest.TestCase):
    def test_input_change_invalidates_the_whole_downstream_chain(self) -> None:
        state = build_state()
        result = invalidation.propagate(
            state,
            input_ids=["IN-001"],
            cause="输入数据被替换",
            cause_ref="IN-001",
        )
        invalidated = {item["ref"] for item in result["invalidated"]}
        self.assertEqual(invalidated, {"AR-001", "AR-002", "AR-003", "AR-004", "AR-005"})
        statuses = {item["id"]: item["status"] for item in state["artifacts"]}
        self.assertTrue(all(value == "invalidated" for value in statuses.values()))
        self.assertEqual(state["artifacts"][0]["invalidated_by"]["cause"], "输入数据被替换")

    def test_downstream_order_is_reverse_topological(self) -> None:
        state = build_state()
        order = invalidation.downstream_of(state, ["AR-001"])
        self.assertNotIn("AR-001", order)
        # Deepest dependents come first: manifest before DOCX before source.
        self.assertLess(order.index("AR-004"), order.index("AR-003"))
        self.assertLess(order.index("AR-003"), order.index("AR-002"))

    def test_review_bound_to_invalidated_artifact_becomes_stale(self) -> None:
        state = build_state()
        result = invalidation.propagate(
            state,
            input_ids=["IN-001"],
            cause="输入数据被替换",
        )
        self.assertIn("RV-001", result["stale_reviews"])
        self.assertEqual(state["reviews"][0]["status"], "stale")

    def test_release_falls_back_when_verified_project_is_invalidated(self) -> None:
        state = build_state()
        result = invalidation.propagate(
            state,
            input_ids=["IN-001"],
            cause="输入数据被替换",
        )
        self.assertEqual(result["release_status_before"], "verified")
        self.assertEqual(state["release"]["status"], "in_progress")

    def test_invalidated_artifacts_are_kept_as_history(self) -> None:
        state = build_state()
        invalidation.propagate(state, input_ids=["IN-001"], cause="输入数据被替换")
        self.assertEqual(len(state["artifacts"]), 5)
        for artifact in state["artifacts"]:
            self.assertIsNotNone(artifact["invalidated_at"])

    def test_plan_new_version_invalidates_artifacts_produced_from_it(self) -> None:
        state = build_state()
        state["plans"].append(
            {
                "id": "PL-001",
                "type": "analysis",
                "version": 1,
                "path": "plans/PL-001-analysis-v1.json",
                "sha256": "b" * 64,
                "status": "confirmed",
                "decision_id": None,
                "submitted_at": "2026-01-01T00:00:00+00:00",
                "confirmed_at": "2026-01-01T00:00:00+00:00",
                "supersedes": None,
            }
        )
        state["artifacts"][0]["produced_by"]["plan_id"] = "PL-001"
        result = invalidation.propagate(
            state,
            plan_ids=["PL-001"],
            cause="分析计划提交新版本",
            cause_ref="PL-001",
        )
        invalidated = {item["ref"] for item in result["invalidated"]}
        self.assertEqual(invalidated, {"AR-001", "AR-002", "AR-003", "AR-004", "AR-005"})

    def test_snapshot_change_marks_review_stale_without_invalidation(self) -> None:
        state = build_state()
        state["artifacts"][2]["sha256"] = "f" * 64
        stale = invalidation.stale_reviews_for_snapshot_change(state)
        self.assertIn("RV-001", stale)
        self.assertEqual(state["reviews"][0]["status"], "stale")
        self.assertEqual(state["artifacts"][2]["status"], "succeeded")

    def test_real_artifact_names_are_covered_by_graph_propagation(self) -> None:
        state = build_state()
        kinds = {item["kind"] for item in state["artifacts"]}
        self.assertTrue(
            {
                "analysis_results",
                "report_markdown",
                "report_docx",
                "artifact_manifest",
                "layout_report",
            }.issubset(kinds)
        )
        result = invalidation.propagate(state, input_ids=["IN-001"], cause="数据变更")
        self.assertEqual(len(result["invalidated"]), 5)


if __name__ == "__main__":
    unittest.main()
