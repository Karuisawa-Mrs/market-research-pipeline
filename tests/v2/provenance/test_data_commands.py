"""Engine level tests for the data commands (Step 5).

The commands live in mrp.engine.commands.data, so these tests call the
engine directly and the CLI wiring is covered by test_cli_provenance.py.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands, tracks
from mrp.engine.state import save_state
from tests.v2.provenance import fixtures


class InspectCommandTests(unittest.TestCase):
    """The inspect command registers an immutable input and a profile."""

    def test_the_input_is_copied_into_the_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            entry = state["inputs"][0]
            self.assertTrue(entry["path"].startswith("inputs/IN-001/"))
            self.assertTrue((project / entry["path"]).is_file())
            self.assertEqual(entry["origin"], "real")

    def test_the_profile_reports_the_columns_and_the_row_markers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            artifacts = state["artifacts"]
            self.assertTrue(artifacts)
            profile_path = next(
                item["path"] for item in artifacts if item["kind"] == "data_profile"
            )
            profile = json.loads((project / profile_path).read_text(encoding="utf-8"))
            self.assertEqual(profile["row_count"], 2)
            self.assertEqual(profile["column_count"], 2)
            self.assertEqual(profile["row_marker_columns"], [])

    def test_a_simulated_input_without_an_audit_is_warned_about(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            source = Path(directory) / "external.csv"
            source.write_text(
                "_data_origin,_simulation_plan_sha256\nsimulated,"
                + "b" * 64
                + "\n",
                encoding="utf-8",
                newline="\n",
            )
            result = commands.inspect_command(
                project, input_path=source, origin="simulated"
            )
            self.assertFalse(result["verified_for_analysis"])
            self.assertTrue(result["warnings"])

    def test_a_real_input_carrying_simulated_columns_is_warned_about(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            source = Path(directory) / "mixed.csv"
            source.write_text(
                "_data_origin,_simulation_plan_sha256\nsimulated,"
                + "b" * 64
                + "\n",
                encoding="utf-8",
                newline="\n",
            )
            result = commands.inspect_command(
                project, input_path=source, origin="real"
            )
            self.assertFalse(result["verified_for_analysis"])
            self.assertTrue(result["warnings"])

    def test_a_missing_input_file_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            with self.assertRaises(MrpError) as raised:
                commands.inspect_command(
                    project,
                    input_path=Path(directory) / "absent.csv",
                    origin="real",
                )
            self.assertEqual(raised.exception.code, ErrorCode.FILE_NOT_FOUND.value)
            self.assertEqual(raised.exception.exit_code, 2)


class TrackCommandTests(unittest.TestCase):
    """The track command sets the analysis and the rehearsal track."""

    def test_setting_the_analysis_track_derives_the_release_class(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            decision_id = fixtures.confirm_data_gate(project)
            result = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=decision_id,
            )
            self.assertEqual(result["track"]["origin"], "real")
            self.assertEqual(result["track_mode"], "real")
            self.assertEqual(result["release_class_after"], "evidence")
            state = fixtures.state_of(project)
            self.assertEqual(state["release"]["release_class"], "evidence")

    def test_setting_the_rehearsal_track_keeps_the_release_class(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            self.assertEqual(state["release"]["release_class"], "rehearsal")
            self.assertEqual(state["tracks"]["mode"], "simulated_rehearsal")

    def test_two_tracks_with_different_origins_mean_separate_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            decision_id = fixtures.confirm_data_gate(project)
            commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=decision_id,
            )
            state = fixtures.state_of(project)
            state["tracks"]["rehearsal"] = {
                "dataset_input_id": "IN-002",
                "origin": "simulated",
                "provenance_chain": [],
                "simulation_audit_id": "AR-001",
                "row_marker": {"column": "_data_origin", "value": "simulated"},
                "checked_at": "2026-12-19T00:00:00+00:00",
            }
            save_state(project, state)
            status = commands.track_status_command(project)
            self.assertEqual(status["derived_mode"], "separate_tracks")

    def test_switching_the_track_invalidates_the_downstream_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            state["artifacts"].append(
                {
                    "id": "AR-050",
                    "kind": "analysis_results",
                    "path": "artifacts/results.json",
                    "sha256": "e" * 64,
                    "bytes": 1,
                    "status": "succeeded",
                    "produced_by": {
                        "command": "analyze",
                        "run_id": "RUN-abcdef123456",
                        "app_version": "2.0.0-dev",
                        "plan_id": None,
                    },
                    "inputs": [{"ref": "IN-001", "sha256": "f" * 64}],
                    "depends_on": [],
                    "provenance": {"track": "real", "origin": "real", "chain": []},
                    "supersedes": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "invalidated_at": None,
                    "invalidated_by": None,
                }
            )
            save_state(project, state)
            decision_id = fixtures.confirm_data_gate(project)
            result = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id="IN-001",
                decision_id=decision_id,
            )
            self.assertTrue(result["invalidated"])

    def test_a_missing_decision_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            with self.assertRaises(MrpError) as raised:
                commands.track_set_command(
                    project,
                    slot="analysis",
                    dataset_input_id="IN-001",
                    decision_id="D-404",
                )
            self.assertEqual(raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value)
            self.assertEqual(raised.exception.exit_code, 3)

    def test_an_unknown_track_slot_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            decision_id = fixtures.confirm_data_gate(project)
            with self.assertRaises(MrpError) as raised:
                commands.track_set_command(
                    project,
                    slot="archive",
                    dataset_input_id="IN-001",
                    decision_id=decision_id,
                )
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)


class SimulateCommandTests(unittest.TestCase):
    """The simulate command generates the dataset, the audit and the table."""

    def test_the_simulation_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = _simulated_project(Path(directory) / "a")
            second = _simulated_project(Path(directory) / "b")
            self.assertEqual(
                _dataset_digest(first), _dataset_digest(second)
            )

    def test_the_audit_binds_the_plan_and_the_output_hash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            audit = next(
                item
                for item in state["artifacts"]
                if item["kind"] == "simulation_audit"
            )
            document = json.loads(
                (project / audit["path"]).read_text(encoding="utf-8")
            )
            entry = state["inputs"][0]
            self.assertEqual(document["output_sha256"], entry["sha256"])
            self.assertEqual(document["release_class"], "rehearsal")
            self.assertEqual(document["simulation_plan_id"], "PL-003")
            self.assertEqual(entry["simulation_audit_id"], audit["id"])
            self.assertTrue(entry["row_marker_verified"])

    def test_the_rows_carry_the_simulation_markers(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            path = project / state["inputs"][0]["path"]
            lines = path.read_text(encoding="utf-8").splitlines()
            header = lines[0].split(",")
            self.assertIn("_data_origin", header)
            self.assertIn("_simulation_plan_sha256", header)
            index = header.index("_data_origin")
            for line in lines[1:]:
                self.assertEqual(line.split(",")[index], "simulated")

    def test_a_plan_without_a_coverage_ratio_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            plan = next(
                item for item in state["plans"] if item["type"] == "simulation"
            )
            path = project / plan["path"]
            document = json.loads(path.read_text(encoding="utf-8"))
            del document["coverage_ratio"]
            _rewrite_registered_plan(project, plan, document)
            with self.assertRaises(MrpError) as raised:
                commands.simulate_command(project, plan_id=plan["id"])
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            self.assertEqual(raised.exception.exit_code, 2)

    def test_a_key_distribution_that_does_not_sum_to_one_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            ids = fixtures.submit_plans(project, with_quality=False)
            state = fixtures.state_of(project)
            plan = next(
                item for item in state["plans"] if item["type"] == "simulation"
            )
            path = project / plan["path"]
            document = json.loads(path.read_text(encoding="utf-8"))
            document["key_distributions"][0]["probabilities"][0]["proportion"] = 0.9
            _rewrite_registered_plan(project, plan, document)
            with self.assertRaises(MrpError) as raised:
                commands.simulate_command(project, plan_id=ids["simulation"])
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            self.assertEqual(raised.exception.exit_code, 2)

    def test_a_simulated_output_may_not_overwrite_a_registered_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            ids = fixtures.submit_plans(project, with_quality=False)
            state = fixtures.state_of(project)
            plan = next(
                item for item in state["plans"] if item["type"] == "simulation"
            )
            path = project / plan["path"]
            document = json.loads(path.read_text(encoding="utf-8"))
            document["output"] = state["inputs"][0]["path"]
            _rewrite_registered_plan(project, plan, document)
            before = _digest_of(project / state["inputs"][0]["path"])
            with self.assertRaises(MrpError) as raised:
                commands.simulate_command(project, plan_id=ids["simulation"])
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(before, _digest_of(project / state["inputs"][0]["path"]))


class QualityCommandTests(unittest.TestCase):
    """The quality command produces a derived dataset with a parent chain."""

    def test_the_quality_command_propagates_the_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            state["artifacts"].append(
                {
                    "id": "AR-009",
                    "kind": "analysis_results",
                    "path": "artifacts/results.json",
                    "sha256": "e" * 64,
                    "bytes": 1,
                    "status": "succeeded",
                    "produced_by": {
                        "command": "analyze",
                        "run_id": "RUN-abcdef123456",
                        "app_version": "2.0.0-dev",
                        "plan_id": None,
                    },
                    "inputs": [{"ref": "IN-001", "sha256": "f" * 64}],
                    "depends_on": [],
                    "provenance": {"track": "simulated", "origin": "simulated", "chain": []},
                    "supersedes": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "invalidated_at": None,
                    "invalidated_by": None,
                }
            )
            save_state(project, state)
            ids = fixtures.submit_plans(
                project,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="inputs/IN-002/cleaned.csv",
            )
            result = commands.quality_command(project, plan_id=ids["quality"])
            self.assertTrue(result["invalidated"])

    def test_a_quality_plan_of_the_wrong_type_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(project, with_quality=False)
            with self.assertRaises(MrpError) as raised:
                commands.quality_command(project, plan_id=ids["simulation"])
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)

    def test_a_quality_output_outside_the_inputs_directory_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(
                project,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="artifacts/cleaned.csv",
            )
            with self.assertRaises(MrpError) as raised:
                commands.quality_command(project, plan_id=ids["quality"])
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)

    def test_a_quality_plan_may_not_write_outside_the_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(
                project,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="../escape.csv",
            )
            with self.assertRaises(MrpError) as raised:
                commands.quality_command(project, plan_id=ids["quality"])
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)


class TrackModeTests(unittest.TestCase):
    """The derived track mode and the release class."""

    def test_an_empty_project_has_no_track_mode(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            self.assertEqual(tracks.derive_track_mode(state), "undecided")
            self.assertIsNone(tracks.derive_release_class(state))

    def test_the_release_class_follows_the_data_track(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            self.assertEqual(tracks.derive_release_class(state), "rehearsal")
            self.assertEqual(state["release"]["release_class"], "rehearsal")


def _rewrite_registered_plan(project: Path, plan: dict[str, object], document: dict) -> None:
    """Rewrite a registered plan file and update its registered digest.

    The plan files are immutable in normal use, so the digest is updated
    here to reach the checks that come after the staleness check.
    """

    from mrp.domain.hashing import sha256_file
    from mrp.engine.state import load_state, save_state

    path = project / str(plan["path"])
    payload = (
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=False) + chr(10)
    ).encode("utf-8")
    path.write_bytes(payload)
    state = load_state(project)
    for item in state["plans"]:
        if item["id"] == plan["id"]:
            item["sha256"] = sha256_file(path)
    save_state(project, state)


def _simulated_project(directory: Path) -> Path:
    """Create a project with one simulated dataset and its audit."""

    from tests.v2.engine_helpers import make_project

    root = Path(directory).resolve()
    project = make_project(root / "project", title="模拟轨测试项目")
    ids = fixtures.submit_plans(project)
    commands.simulate_command(project, plan_id=ids["simulation"])
    return project


def _dataset_digest(project: Path) -> str:
    """Return the digest of the simulated dataset of a project."""

    from mrp.domain.hashing import sha256_file

    state = fixtures.state_of(project)
    return sha256_file(project / state["inputs"][0]["path"])


def _digest_of(path: Path) -> str:
    """Return the digest of one file."""

    from mrp.domain.hashing import sha256_file

    return sha256_file(path)


if __name__ == "__main__":
    unittest.main()
