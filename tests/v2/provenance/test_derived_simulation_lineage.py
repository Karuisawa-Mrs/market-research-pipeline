"""Regression tests for analysing quality-derived simulated datasets.

The survey path is simulate -> quality -> track set analysis -> analyze.
The generation audit certifies the root simulated draw; every derived input
is certified by its cumulative quality lineage instead of being compared with
the original output hash.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_file
from mrp.engine import commands, provenance
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import make_project
from tests.v2.provenance import fixtures


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _analysis_document(input_path: str, variables: list[str]) -> dict[str, Any]:
    return {
        "schema_version": "2.0",
        "status": "proposed",
        "plan_version": 1,
        "input": input_path,
        "methods": [
            {
                "id": "desc",
                "type": "descriptive",
                "variables": variables,
                "rationale": "只描述模拟演练数据的基本分布。",
            }
        ],
        "inference_scope": "仅用于教学演练的描述性结果，不外推真实总体。",
        "multiplicity_disclosure": "本计划只有一个描述方法，不作确证性推断。",
        "confirmed_at": "2026-12-21T00:00:00Z",
    }


def _simulated_root(directory: Path) -> tuple[Path, dict[str, str]]:
    project = make_project(directory / "project", title="衍生模拟数据溯源测试")
    ids = fixtures.submit_plans(project, with_quality=False)
    commands.simulate_command(project, plan_id=ids["simulation"])
    return project, ids


def _derived_project(directory: Path) -> tuple[Path, dict[str, str], dict[str, Any]]:
    project, ids = _simulated_root(directory)
    plan_id = _confirm_quality(
        project,
        "inputs/IN-001/simulated-responses.csv",
        "inputs/IN-002/cleaned.csv",
        operations=[{"type": "derive", "new_column": "double_usage", "expression": "usage_score * 2"}],
    )
    ids["quality"] = plan_id
    result = commands.quality_command(project, plan_id=plan_id)
    return project, ids, result


def _confirm_quality(
    project: Path,
    input_path: str,
    output_path: str,
    *,
    operations: list[dict[str, Any]] | None = None,
) -> str:
    drafts = project / "drafts"
    document = fixtures.quality_plan(input_path, output_path)
    if operations is not None:
        document["operations"] = operations
    path = _write_json(drafts / "quality-next.json", document)
    submitted = commands.plan_submit_command(project, plan_type="quality", plan_file=path)
    commands.plan_confirm_command(
        project,
        plan_id=submitted["plan"]["id"],
        decision_id=fixtures.confirm_data_gate(project),
    )
    return str(submitted["plan"]["id"])


def _active_data_decision(project: Path) -> str:
    state = load_state(project)
    return next(
        str(item["id"])
        for item in reversed(state["decisions"])
        if item["gate"] == "data" and item["status"] == "active"
    )


class DerivedSimulatedLineageTests(unittest.TestCase):
    """A derived simulated input must be usable on the analysis track."""

    def test_quality_keeps_generation_audit_and_track_and_analyze_accept_derived(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, ids, result = _derived_project(Path(directory))
            derived = result["derived_dataset"]
            state = fixtures.state_of(project)
            audit_id = state["inputs"][0]["simulation_audit_id"]
            audit = next(item for item in state["artifacts"] if item["id"] == audit_id)
            self.assertEqual(audit["kind"], "simulation_audit")
            self.assertEqual(audit["status"], "succeeded")
            self.assertEqual(audit["invalidated_at"], None)
            self.assertEqual(derived["provenance"]["chain"], ["IN-001"])
            self.assertEqual(derived["provenance"]["simulation_audit_id"], audit_id)
            self.assertNotEqual(derived["sha256"], state["inputs"][0]["sha256"])

            checked = provenance.verify_dataset(
                state,
                project,
                dataset_input_id=derived["id"],
                release_class="rehearsal",
                require_current_track=False,
            )
            self.assertEqual(checked.details["root_input_id"], "IN-001")
            self.assertEqual(checked.details["audit"]["output_sha256"], state["inputs"][0]["sha256"])
            self.assertNotEqual(checked.details["audit"]["output_sha256"], derived["sha256"])

            decision_id = fixtures.confirm_gate(project, "method")
            moved = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=derived["id"],
                decision_id=_active_data_decision(project),
            )
            self.assertEqual(moved["track"]["origin"], "simulated")
            self.assertEqual(moved["release_class_after"], "rehearsal")
            self.assertEqual(moved["track"]["provenance_chain"], ["IN-001"])
            self.assertEqual(moved["verification"]["details"]["root_input_id"], "IN-001")

            draft = _write_json(
                project / "drafts" / "analysis-derived.json",
                _analysis_document(derived["path"], ["usage_score"]),
            )
            submitted = commands.plan_submit_command(project, plan_type="analysis", plan_file=draft)
            commands.plan_confirm_command(
                project,
                plan_id=submitted["plan"]["id"],
                decision_id=decision_id,
            )
            analyzed = commands.analyze_command(project, plan_id=submitted["plan"]["id"])
            self.assertEqual(analyzed["artifact"]["status"], "succeeded")
            self.assertEqual(analyzed["result"]["execution_status"], "succeeded")
            final_state = fixtures.state_of(project)
            self.assertEqual(final_state["tracks"]["analysis"]["dataset_input_id"], derived["id"])
            self.assertEqual(final_state["inputs"][0]["sha256"], state["inputs"][0]["sha256"])
            self.assertEqual(final_state["inputs"][0]["origin"], "simulated")

    def test_two_quality_generations_record_cumulative_lineage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, first = _derived_project(Path(directory))
            first_id = first["derived_dataset"]["id"]
            commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=first_id,
                decision_id=_active_data_decision(project),
            )
            second_plan = _confirm_quality(project, first["derived_dataset"]["path"], "inputs/IN-003/cleaned-again.csv")
            second = commands.quality_command(project, plan_id=second_plan)
            derived = second["derived_dataset"]
            self.assertEqual(derived["id"], "IN-003")
            self.assertEqual(derived["provenance"]["chain"], ["IN-001", first_id])
            state = fixtures.state_of(project)
            checked = provenance.verify_dataset(
                state,
                project,
                dataset_input_id=derived["id"],
                require_current_track=False,
            )
            self.assertEqual(checked.provenance_chain, ["IN-001", first_id])
            self.assertEqual([edge["child_input_id"] for edge in checked.details["quality_edges"]], [first_id, derived["id"]])
            moved = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=derived["id"],
                decision_id=_active_data_decision(project),
            )
            self.assertEqual(moved["track"]["provenance_chain"], ["IN-001", first_id])
            self.assertEqual(moved["track_mode"], "simulated_rehearsal")

    def test_legacy_invalidated_audit_can_still_certify_its_lineage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            audit_id = state["inputs"][0]["simulation_audit_id"]
            audit = next(item for item in state["artifacts"] if item["id"] == audit_id)
            # Models a project produced by v2.0.0: the certificate was marked
            # invalidated during quality, but its registered file is intact.
            audit["status"] = "invalidated"
            audit["invalidated_at"] = "2026-12-21T00:00:00+00:00"
            audit["invalidated_by"] = {"cause": "legacy", "cause_ref": "PL-legacy", "at": "2026-12-21T00:00:00+00:00"}
            save_state(project, state)
            checked = provenance.verify_dataset(
                state,
                project,
                dataset_input_id=result["derived_dataset"]["id"],
                require_current_track=False,
            )
            self.assertEqual(checked.simulation_audit_id, audit_id)
            moved = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=result["derived_dataset"]["id"],
                decision_id=_active_data_decision(project),
            )
            self.assertEqual(moved["track"]["origin"], "simulated")


    def test_legacy_direct_parent_chain_is_accepted_but_canonicalized_in_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, first = _derived_project(Path(directory))
            first_id = first["derived_dataset"]["id"]
            commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=first_id,
                decision_id=_active_data_decision(project),
            )
            second_plan = _confirm_quality(project, first["derived_dataset"]["path"], "inputs/IN-003/cleaned-again.csv")
            second = commands.quality_command(project, plan_id=second_plan)
            state = fixtures.state_of(project)
            # v2.0.0 wrote only the direct parent here; its parent pointers and
            # immutable plan documents are still intact.
            state["inputs"][-1]["provenance"]["chain"] = [first_id]
            save_state(project, state)
            checked = provenance.verify_dataset(state, project, dataset_input_id=second["derived_dataset"]["id"], require_current_track=False)
            self.assertEqual(checked.provenance_chain, ["IN-001", first_id])
            self.assertTrue(checked.details["quality"]["legacy_direct_parent_chain"])
            self.assertEqual(checked.details["quality"]["chain"], ["IN-001", first_id])
            moved = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=second["derived_dataset"]["id"],
                decision_id=_active_data_decision(project),
            )
            self.assertEqual(moved["track"]["provenance_chain"], ["IN-001", first_id])

    def test_repointing_second_hop_parent_to_root_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, first = _derived_project(Path(directory))
            first_id = first["derived_dataset"]["id"]
            commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=first_id,
                decision_id=_active_data_decision(project),
            )
            second_plan = _confirm_quality(project, first["derived_dataset"]["path"], "inputs/IN-003/cleaned-again.csv")
            second = commands.quality_command(project, plan_id=second_plan)
            self.assertEqual(second["derived_dataset"]["id"], "IN-003")
            state = fixtures.state_of(project)
            child = state["inputs"][-1]
            child["provenance"]["parent_input_id"] = "IN-001"
            child["provenance"]["chain"] = ["IN-001"]
            save_state(project, state)
            before = (project / "project.json").read_bytes()
            with self.assertRaises(MrpError) as raised:
                commands.track_set_command(
                    project,
                    slot="analysis",
                    dataset_input_id="IN-003",
                    decision_id=_active_data_decision(project),
                )
            self.assertEqual(raised.exception.code, ErrorCode.PROVENANCE_AUDIT_MISMATCH.value)
            self.assertIn("input/output", raised.exception.reason)
            self.assertEqual((project / "project.json").read_bytes(), before)
            # Even if the hidden middle file is now modified, the forged edge
            # must not let the root certificate validate the child.
            middle = project / "inputs" / "IN-002" / "cleaned.csv"
            middle.write_bytes(middle.read_bytes() + b" ")
            with self.assertRaises(MrpError) as forged:
                provenance.verify_dataset(fixtures.state_of(project), project, dataset_input_id="IN-003", require_current_track=False)
            self.assertEqual(forged.exception.code, ErrorCode.PROVENANCE_AUDIT_MISMATCH.value)

    def test_legacy_real_two_hop_lineage_is_accepted_and_canonicalized(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = make_project(root / "project", title="真实两跳兼容")
            source = root / "real.csv"
            source.write_text("id,score\n1,3\n2,4\n3,3\n", encoding="utf-8", newline="\n")
            inspected = commands.inspect_command(project, input_path=source, origin="real")
            fixtures.confirm_gate(project, "purpose")
            fixtures.confirm_gate(project, "design")
            fixtures.confirm_data_gate(project)
            first_plan = _confirm_quality(project, inspected["input"]["path"], "inputs/IN-002/clean-a.csv")
            first = commands.quality_command(project, plan_id=first_plan)
            commands.track_set_command(project, slot="analysis", dataset_input_id="IN-002", decision_id=_active_data_decision(project))
            second_plan = _confirm_quality(project, first["derived_dataset"]["path"], "inputs/IN-003/clean-b.csv")
            commands.quality_command(project, plan_id=second_plan)
            state = fixtures.state_of(project)
            state["inputs"][-1]["provenance"]["chain"] = ["IN-002"]
            save_state(project, state)
            checked = provenance.verify_dataset(state, project, dataset_input_id="IN-003", require_current_track=False)
            self.assertEqual(checked.origin, "real")
            self.assertEqual(checked.provenance_chain, ["IN-001", "IN-002"])
            self.assertEqual(checked.simulation_audit_id, None)
            moved = commands.track_set_command(project, slot="analysis", dataset_input_id="IN-003", decision_id=_active_data_decision(project))
            self.assertEqual(moved["track"]["provenance_chain"], ["IN-001", "IN-002"])
            self.assertEqual(moved["release_class_after"], "evidence")


class DerivedSimulationTamperTests(unittest.TestCase):
    """Tampering anywhere on a lineage is refused without changing the project."""

    def _assert_track_refused(self, project: Path, code: ErrorCode) -> None:
        state = fixtures.state_of(project)
        derived = state["inputs"][-1]
        before = (project / "project.json").read_bytes()
        with self.assertRaises(MrpError) as raised:
            commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=derived["id"],
                decision_id=_active_data_decision(project),
            )
        self.assertEqual(raised.exception.code, code.value)
        self.assertEqual((project / "project.json").read_bytes(), before)

    def test_tampered_derived_output_is_a_hash_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            target = project / result["output_path"]
            target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")
            self._assert_track_refused(project, ErrorCode.HASH_MISMATCH)

    def test_tampered_root_after_quality_is_a_hash_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, _ = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            root = project / state["inputs"][0]["path"]
            root.write_text(root.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")
            self._assert_track_refused(project, ErrorCode.HASH_MISMATCH)

    def test_changed_derived_marker_with_rehashed_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            target = project / result["output_path"]
            text = target.read_text(encoding="utf-8")
            lines = text.splitlines()
            header = lines[0].split(",")
            origin_index = header.index("_data_origin")
            fields = lines[1].split(",")
            fields[origin_index] = "real"
            lines[1] = ",".join(fields)
            target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            derived = next(item for item in state["inputs"] if item["path"] == result["output_path"])
            derived["sha256"] = sha256_file(target)
            derived["bytes"] = target.stat().st_size
            save_state(project, state)
            self._assert_track_refused(project, ErrorCode.PROVENANCE_ROW_MARKER_INVALID)

    def test_dropped_marker_with_rehashed_file_is_refused(self) -> None:
        import pandas as pd

        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            target = project / result["output_path"]
            frame = pd.read_csv(target).drop(columns=["_simulation_plan_sha256"])
            frame.to_csv(target, index=False, encoding="utf-8", lineterminator="\n")
            derived = next(item for item in state["inputs"] if item["path"] == result["output_path"])
            derived["sha256"] = sha256_file(target)
            derived["bytes"] = target.stat().st_size
            save_state(project, state)
            self._assert_track_refused(project, ErrorCode.PROVENANCE_ROW_MARKER_INVALID)

    def test_relabelling_derived_input_real_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            derived = next(item for item in state["inputs"] if item["path"] == result["output_path"])
            derived["origin"] = "real"
            save_state(project, state)
            self._assert_track_refused(project, ErrorCode.PROVENANCE_AUDIT_MISMATCH)

    def test_registered_quality_plan_hash_must_match(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            derived = state["inputs"][-1]
            derived["provenance"]["quality_plan_sha256"] = "f" * 64
            save_state(project, state)
            self._assert_track_refused(project, ErrorCode.PROVENANCE_AUDIT_MISMATCH)

    def test_wrong_audit_binding_on_derived_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, _ = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            state["inputs"][-1]["simulation_audit_id"] = "AR-999"
            save_state(project, state)
            self._assert_track_refused(project, ErrorCode.PROVENANCE_AUDIT_MISMATCH)

    def test_missing_or_tampered_audit_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, _ = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            audit_id = state["inputs"][0]["simulation_audit_id"]
            audit = next(item for item in state["artifacts"] if item["id"] == audit_id)
            audit_path = project / audit["path"]
            original = audit_path.read_bytes()
            audit_path.write_bytes(original + b" ")
            self._assert_track_refused(project, ErrorCode.HASH_MISMATCH)
            audit_path.unlink()
            self._assert_track_refused(project, ErrorCode.PROVENANCE_AUDIT_MISMATCH)

    def test_each_required_audit_field_missing_is_refused_even_when_rehashed(self) -> None:
        for field in (
            "output",
            "output_sha256",
            "data_origin",
            "simulation_plan_id",
            "simulation_plan_sha256",
            "questionnaire_sha256",
            "sampling_sha256",
        ):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                project, _, result = _derived_project(Path(directory))
                state = fixtures.state_of(project)
                audit_id = state["inputs"][0]["simulation_audit_id"]
                artifact = next(item for item in state["artifacts"] if item["id"] == audit_id)
                audit_path = project / artifact["path"]
                document = json.loads(audit_path.read_text(encoding="utf-8"))
                document.pop(field, None)
                audit_path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                artifact["sha256"] = sha256_file(audit_path)
                save_state(project, state)
                with self.assertRaises(MrpError) as raised:
                    provenance.verify_dataset(state, project, dataset_input_id=result["derived_dataset"]["id"], require_current_track=False)
                self.assertEqual(raised.exception.code, ErrorCode.PROVENANCE_AUDIT_MISMATCH.value)
                self.assertIn(field, json.dumps(raised.exception.details, ensure_ascii=False))

    def test_user_simulate_audit_cannot_self_declare_builtin_fixture_exemption(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            audit_id = state["inputs"][0]["simulation_audit_id"]
            artifact = next(item for item in state["artifacts"] if item["id"] == audit_id)
            self.assertEqual(artifact["produced_by"]["command"], "simulate")
            audit_path = project / artifact["path"]
            document = json.loads(audit_path.read_text(encoding="utf-8"))
            document["generator"] = "mrp fixture --kind forecast"
            for field in ("simulation_plan_id", "questionnaire_sha256", "sampling_sha256"):
                document[field] = None
            document["simulation_plan_sha256"] = "f" * 64
            audit_path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            artifact["sha256"] = sha256_file(audit_path)
            artifact["bytes"] = audit_path.stat().st_size
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(state, project, dataset_input_id=result["derived_dataset"]["id"], require_current_track=False)
            self.assertEqual(raised.exception.code, ErrorCode.PROVENANCE_AUDIT_MISMATCH.value)

    def test_missing_registered_simulation_plan_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, ids, result = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            plan = next(item for item in state["plans"] if item["id"] == ids["simulation"])
            (project / plan["path"]).unlink()
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(state, project, dataset_input_id=result["derived_dataset"]["id"], require_current_track=False)
            self.assertEqual(raised.exception.code, ErrorCode.PROVENANCE_AUDIT_MISMATCH.value)

    def test_parent_cycle_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, _ = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            state["inputs"][0].setdefault("provenance", {})["parent_input_id"] = "IN-002"
            save_state(project, state)
            self._assert_track_refused(project, ErrorCode.PROVENANCE_AUDIT_MISMATCH)

    def test_parent_plan_hash_mismatch_at_root_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, _ = _derived_project(Path(directory))
            state = fixtures.state_of(project)
            state["inputs"][-1]["provenance"]["simulation_plan_sha256"] = "e" * 64
            save_state(project, state)
            # Every derived row must carry the root simulation-plan hash.
            self._assert_track_refused(project, ErrorCode.PROVENANCE_ROW_MARKER_INVALID)


if __name__ == "__main__":
    unittest.main()
