"""Step 12 验收回归：失效传播只影响当前有效集合，不误伤质量新产物与幂等 track set。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mrp.engine import commands, manifest, registry
from mrp.engine.outcomes import ArtifactStatus
from mrp.engine.state import load_state
from tests.v2 import engine_helpers
from tests.v2.provenance import fixtures


def _simulated_project(directory: Path) -> Path:
    project = engine_helpers.make_project(Path(directory).resolve() / "project", title="失效传播回归")
    ids = fixtures.submit_plans(project)
    commands.simulate_command(project, plan_id=ids["simulation"])
    return project


def _active_data_decision(state: dict) -> str:
    for decision in reversed(state["decisions"]):
        if decision["gate"] == "data" and decision["status"] == "active":
            return str(decision["id"])
    raise AssertionError("缺少 active 的 data 门决策")


class InvalidationReleaseRegressionTests(unittest.TestCase):
    def test_quality_keeps_its_own_new_artifacts_current_while_old_consumers_invalidate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(
                project,
                with_quality=True,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="inputs/IN-002/cleaned.csv",
            )
            commands.quality_command(project, plan_id=ids["quality"])
            state = load_state(project)
            fresh = [item for item in state["artifacts"] if item["produced_by"]["plan_id"] == ids["quality"]]
            self.assertEqual({item["kind"] for item in fresh}, {"data_profile", "data_processing_log"})
            self.assertTrue(all(item["status"] == ArtifactStatus.SUCCEEDED.value for item in fresh), fresh)
            self.assertTrue(all(item["invalidated_by"] is None for item in fresh), fresh)
            # The simulation audit is the immutable generation certificate of
            # the root draw, cited by the derived lineage. Cleaning consumers
            # invalidates results/distributions, never the certificate itself.
            audit = next(item for item in state["artifacts"] if item["kind"] == "simulation_audit")
            self.assertEqual(audit["status"], ArtifactStatus.SUCCEEDED.value)
            self.assertIsNone(audit["invalidated_by"])
            distribution = next(item for item in state["artifacts"] if item["kind"] == "simulation_distributions")
            self.assertEqual(distribution["status"], ArtifactStatus.INVALIDATED.value)
            self.assertIn("质量清洗改写了数据集", distribution["invalidated_by"]["cause"])
            derived = next(item for item in state["inputs"] if item["id"] == "IN-002")
            self.assertEqual(derived["provenance"]["parent_input_id"], "IN-001")
            self.assertEqual(derived["provenance"]["quality_plan_id"], ids["quality"])
            self.assertEqual(derived["simulation_audit_id"], audit["id"])

    def test_track_set_reaffirming_the_same_dataset_is_idempotent_and_keeps_audit_valid(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = load_state(project)
            self.assertEqual(state["tracks"]["analysis"]["dataset_input_id"], "IN-001")
            before = [(item["id"], item["status"]) for item in state["artifacts"]]
            result = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=_active_data_decision(state),
            )
            self.assertEqual(result["invalidated"], [])
            self.assertEqual(result["stale_reviews"], [])
            self.assertEqual(result["release_status_before"], result["release_status_after"])
            after = load_state(project)
            self.assertEqual(after["tracks"]["analysis"]["dataset_input_id"], "IN-001")
            self.assertEqual([(item["id"], item["status"]) for item in after["artifacts"]], before)
            audit = next(item for item in after["artifacts"] if item["kind"] == "simulation_audit")
            self.assertEqual(audit["status"], ArtifactStatus.SUCCEEDED.value)

    def test_stale_release_reasons_do_not_treat_invalidated_history_as_unresolved_blocker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = engine_helpers.make_project(Path(directory) / "project", mode="full-survey")
            state = load_state(project)
            state["release"]["status"] = "finalized"
            before = manifest.stale_release_reasons(state)
            registry.register_artifact(
                state,
                kind="analysis_results",
                relative_path="artifacts/AR-900-analysis_results.json",
                sha256="e" * 64,
                bytes_count=1,
                command="analyze",
                status=ArtifactStatus.INVALIDATED.value,
            )
            state["artifacts"][-1]["invalidated_at"] = "2026-12-21T00:00:00+00:00"
            state["artifacts"][-1]["invalidated_by"] = {"cause": "数据轨切换", "cause_ref": "D-003", "at": "2026-12-21T00:00:00+00:00"}
            after = manifest.stale_release_reasons(state)
            self.assertEqual(after, before)
            self.assertFalse(any("失效产物" in reason for reason in after), after)


if __name__ == "__main__":
    unittest.main()
