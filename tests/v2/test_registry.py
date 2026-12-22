"""Registry, lock, manifest and CLI tests for the v2 engine (Step 3)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_file, subject_snapshot_sha256
from mrp.domain.ids import next_id
from mrp.engine import manifest as manifest_engine
from mrp.engine import registry
from mrp.engine.lock import lock_path, project_lock, read_lock
from mrp.engine.state import load_state
from tests.v2.engine_helpers import (
    artifact_entry,
    input_entry,
    make_input_file,
    make_project,
    review_entry,
)


class IdentifierTests(unittest.TestCase):
    def test_next_id_never_reuses_a_number(self) -> None:
        self.assertEqual(next_id("decision", []), "D-001")
        self.assertEqual(next_id("decision", ["D-001", "D-002"]), "D-003")
        self.assertEqual(next_id("artifact", ["AR-001", "AR-009"]), "AR-010")
        self.assertEqual(next_id("input", ["IN-001"]), "IN-002")
        self.assertEqual(next_id("plan", ["PL-001"]), "PL-002")

    def test_next_id_ignores_identifiers_of_other_kinds(self) -> None:
        self.assertEqual(next_id("review", ["D-001", "AR-002"]), "RV-001")


class DecisionRegistryTests(unittest.TestCase):
    def test_decision_records_confirmation_and_dependencies(self) -> None:
        state = {"decisions": []}
        record = registry.register_decision(
            state,
            gate="purpose",
            topic="研究用途",
            decision="用于课程研究",
            rationale="课程要求",
            evidence_refs=[{"kind": "external", "ref": "doc.pdf", "sha256": None}],
            depends_on=[],
        )
        self.assertEqual(record["id"], "D-001")
        self.assertEqual(record["status"], "active")
        self.assertEqual(record["confirmation"]["confirmed_by"], "user")
        self.assertTrue(record["confirmation"]["confirmed_at"])

    def test_superseding_a_decision_keeps_the_old_record(self) -> None:
        state = {"decisions": []}
        first = registry.register_decision(
            state,
            gate="purpose",
            topic="t",
            decision="d1",
            rationale="r1",
        )
        second = registry.register_decision(
            state,
            gate="purpose",
            topic="t",
            decision="d2",
            rationale="r2",
            supersedes=first["id"],
        )
        self.assertEqual(len(state["decisions"]), 2)
        self.assertEqual(state["decisions"][0]["status"], "superseded")
        self.assertEqual(state["decisions"][0]["superseded_by"], second["id"])
        self.assertEqual(second["supersedes"], first["id"])

    def test_empty_decision_text_is_rejected(self) -> None:
        state = {"decisions": []}
        with self.assertRaises(MrpError):
            registry.register_decision(
                state, gate="purpose", topic="t", decision="", rationale="r"
            )

    def test_unknown_gate_is_rejected(self) -> None:
        state = {"decisions": []}
        with self.assertRaises(MrpError):
            registry.register_decision(
                state, gate="unknown", topic="t", decision="d", rationale="r"
            )

    def test_gate_status_reports_confirmation_per_gate(self) -> None:
        state = {"decisions": []}
        registry.register_decision(
            state, gate="purpose", topic="t", decision="d", rationale="r"
        )
        status = registry.gate_status(state)
        self.assertTrue(status["purpose"]["confirmed"])
        self.assertFalse(status["design"]["confirmed"])
        self.assertEqual(status["purpose"]["decision_ids"], ["D-001"])


class InputAndPlanRegistryTests(unittest.TestCase):
    def test_input_registration_records_the_file_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            path = make_input_file(project, "inputs/data.csv", "a,b\n1,2\n")
            state = load_state(project)
            record = registry.register_input(
                state,
                project_dir=project,
                relative_path="inputs/data.csv",
                kind="dataset",
                origin="real",
            )
            self.assertEqual(record["id"], "IN-001")
            self.assertEqual(record["sha256"], sha256_file(path))
            self.assertEqual(record["bytes"], path.stat().st_size)

    def test_missing_input_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            with self.assertRaises(MrpError) as raised:
                registry.register_input(
                    state,
                    project_dir=project,
                    relative_path="inputs/missing.csv",
                    kind="dataset",
                    origin="real",
                )
            self.assertEqual(raised.exception.code, ErrorCode.FILE_NOT_FOUND.value)

    def test_plan_confirmation_requires_an_active_decision(self) -> None:
        state = {
            "plans": [],
            "decisions": [],
        }
        plan = registry.register_plan(
            state,
            plan_type="analysis",
            relative_path="plans/PL-001-analysis-v1.json",
            sha256="a" * 64,
            version=1,
        )
        self.assertEqual(plan["status"], "proposed")
        with self.assertRaises(MrpError) as raised:
            registry.confirm_plan(state, "PL-001", decision_id="D-404")
        self.assertEqual(raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value)

    def test_plan_confirmation_binds_the_decision(self) -> None:
        state = {"plans": [], "decisions": []}
        decision = registry.register_decision(
            state, gate="method", topic="t", decision="d", rationale="r"
        )
        registry.register_plan(
            state,
            plan_type="analysis",
            relative_path="plans/PL-001-analysis-v1.json",
            sha256="a" * 64,
            version=1,
        )
        plan = registry.confirm_plan(state, "PL-001", decision_id=decision["id"])
        self.assertEqual(plan["status"], "confirmed")
        self.assertEqual(plan["decision_id"], decision["id"])
        self.assertTrue(plan["confirmed_at"])

    def test_plan_file_name_encodes_the_version(self) -> None:
        self.assertEqual(
            registry.plan_file_name("PL-001", "analysis", 2), "PL-001-analysis-v2.json"
        )
        self.assertEqual(registry.plan_version_from_path("plans/PL-001-analysis-v3.json"), 3)


class ArtifactRegistryTests(unittest.TestCase):
    def test_artifact_registration_records_provenance_and_dependencies(self) -> None:
        state = {"artifacts": []}
        record = registry.register_artifact(
            state,
            kind="analysis_results",
            relative_path="artifacts/results.json",
            sha256="a" * 64,
            bytes_count=10,
            command="analyze",
            inputs=[{"ref": "IN-001", "sha256": "b" * 64}],
            depends_on=["AR-000"],
            provenance={"track": "real", "origin": "real", "chain": ["IN-001"]},
        )
        self.assertEqual(record["id"], "AR-001")
        self.assertEqual(record["status"], "succeeded")
        self.assertTrue(record["produced_by"]["run_id"].startswith("RUN-"))
        self.assertEqual(record["provenance"]["chain"], ["IN-001"])

    def test_superseding_an_artifact_keeps_the_old_record(self) -> None:
        state = {"artifacts": []}
        first = registry.register_artifact(
            state,
            kind="analysis_results",
            relative_path="artifacts/v1.json",
            sha256="a" * 64,
            bytes_count=1,
            command="analyze",
        )
        registry.register_artifact(
            state,
            kind="analysis_results",
            relative_path="artifacts/v2.json",
            sha256="b" * 64,
            bytes_count=1,
            command="analyze",
            supersedes=first["id"],
        )
        self.assertEqual(state["artifacts"][0]["status"], "superseded")
        self.assertEqual(len(state["artifacts"]), 2)

    def test_current_artifacts_excludes_invalidated_and_superseded(self) -> None:
        state = {"artifacts": []}
        state["artifacts"].append(artifact_entry("AR-001"))
        state["artifacts"].append(artifact_entry("AR-002", status="invalidated"))
        state["artifacts"].append(artifact_entry("AR-003", status="superseded"))
        current = registry.current_artifacts(state)
        self.assertEqual([item["id"] for item in current], ["AR-001"])


class LockTests(unittest.TestCase):
    def test_lock_is_created_and_released(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            with project_lock(project, "analyze"):
                self.assertTrue(lock_path(project).is_file())
                payload = read_lock(project)
                self.assertEqual(payload["command"], "analyze")
            self.assertFalse(lock_path(project).exists())

    def test_second_writer_is_rejected_with_a_state_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            with project_lock(project, "analyze"):
                with self.assertRaises(MrpError) as raised:
                    with project_lock(project, "forecast"):
                        pass
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)
            self.assertEqual(raised.exception.exit_code, 3)


class ManifestTests(unittest.TestCase):
    def test_manifest_binds_artifacts_plans_reviews_and_limitations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["inputs"].append(input_entry("IN-001"))
            state["artifacts"].append(artifact_entry("AR-001"))
            snapshot = subject_snapshot_sha256([{"ref": "AR-001", "sha256": "0" * 64}])
            state["reviews"].append(
                review_entry(
                    "RV-001",
                    artifacts=[{"ref": "AR-001", "sha256": "0" * 64}],
                    snapshot_sha256=snapshot,
                )
            )
            state["limitations"].append(
                {
                    "id": "L-001",
                    "text": "样本有限",
                    "source_issue_id": "F-001",
                    "decision_id": None,
                    "status": "active",
                    "disclosed_in": ["AR-002"],
                    "created_at": "2026-01-01T00:00:00+00:00",
                }
            )
            document = manifest_engine.build_manifest(state)
            self.assertEqual(document["schema_version"], "2.0")
            self.assertEqual(document["artifacts"][0]["ref"], "AR-001")
            self.assertEqual(document["inputs"][0]["ref"], "IN-001")
            self.assertEqual(document["reviews"][0]["ref"], "RV-001")
            self.assertEqual(document["limitations"][0]["ref"], "L-001")
            self.assertTrue(document["software"]["runtime_version"])

    def test_manifest_consistency_detects_a_tampered_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            manifest_path = project / "deliverables" / "manifest.json"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text("{}", encoding="utf-8")
            state["artifacts"].append(
                artifact_entry("AR-009", kind="artifact_manifest", path="deliverables/manifest.json")
            )
            state["release"]["manifest_artifact_id"] = "AR-009"
            problems = manifest_engine.check_manifest_consistency(project, state)
            self.assertEqual(len(problems), 1)
            self.assertEqual(problems[0]["problem"], "tampered")

    def test_manifest_records_other_environment_software_without_false_inconsistency(self) -> None:
        fixture = Path(__file__).resolve().parents[2] / "examples" / "fixtures" / "spice-sales"
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "spice-sales"
            shutil.copytree(fixture, project)
            state = load_state(project)
            stored = json.loads((project / "deliverables" / "manifest.json").read_text(encoding="utf-8"))
            original_software = dict(stored["software"])
            # A finalized artifact may be validated on another machine. Its
            # recorded origin metadata is immutable; today's interpreter must
            # not be treated as tampering.
            with (
                mock.patch.object(manifest_engine.platform, "python_version", return_value="3.11.18"),
                mock.patch.object(manifest_engine.sys, "platform", "linux"),
                mock.patch.object(manifest_engine, "_optional_software", return_value={}),
            ):
                self.assertNotEqual(original_software.get("python"), "3.11.18")
                self.assertEqual(manifest_engine.check_manifest_consistency(project, state), [])
            # Other manifest content is still compared against state.
            tampered = json.loads(json.dumps(stored))
            tampered["title"] = "tampered title"
            body = json.dumps(tampered, ensure_ascii=False, indent=2) + "\n"
            manifest_file = project / "deliverables" / "manifest.json"
            manifest_file.write_text(body, encoding="utf-8")
            record = next(item for item in state["artifacts"] if item["id"] == state["release"]["manifest_artifact_id"])
            record["sha256"] = sha256_file(manifest_file)
            record["bytes"] = len(body.encode("utf-8"))
            problems = manifest_engine.check_manifest_consistency(project, state)
            self.assertTrue(problems)
            self.assertEqual(problems[0]["fields"], ["title"])

    def test_release_blockers_list_missing_pieces(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            reasons = manifest_engine.stale_release_reasons(state)
            self.assertTrue(reasons)
            joined = "；".join(reasons)
            self.assertIn("主交付物", joined)
            self.assertIn("manifest", joined)


if __name__ == "__main__":
    unittest.main()
