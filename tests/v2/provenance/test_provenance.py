"""Fault injection tests for the provenance gate (design section 10.3).

The scenarios are the data track rows of the design fault injection list:

* an evidence project uses a simulated input;
* a simulated input misses the row marker, or a row is tampered with;
* the audit plan hash or the audit output hash does not match;
* an external simulated dataset has no audit;
* the quality chain loses the row markers;
* the two tracks are merged into one plan;
* a report references a result from the other track.

Every conflict must leave the project untouched and exit with code 3.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands, provenance
from mrp.engine.state import save_state
from tests.v2.provenance import fixtures


class ProvenanceRowMarkerTests(unittest.TestCase):
    """Design section 5.2 item 3: the row marker check."""

    def test_a_simulated_dataset_without_the_marker_column_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            entry = state["inputs"][0]
            path = project / entry["path"]
            path.write_text("id,score\n1,3\n", encoding="utf-8", newline="\n")
            state["inputs"][0]["origin"] = "simulated"
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.check_row_markers(
                    _frame(path),
                    origin="simulated",
                    object_name=entry["path"],
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID.value,
            )
            self.assertEqual(raised.exception.exit_code, 3)

    def test_a_partially_tampered_marker_row_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            entry = state["inputs"][0]
            path = project / entry["path"]
            path.write_text(
                "_data_origin,_simulation_plan_sha256\n"
                "simulated," + "a" * 64 + "\n"
                "real," + "a" * 64 + "\n",
                encoding="utf-8",
                newline="\n",
            )
            state["inputs"][0]["origin"] = "simulated"
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.check_row_markers(
                    _frame(path),
                    origin="simulated",
                    object_name=entry["path"],
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID.value,
            )
            self.assertIn("行级标记", raised.exception.reason)

    def test_a_real_dataset_carrying_simulated_columns_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            entry = state["inputs"][0]
            path = project / entry["path"]
            path.write_text(
                "_data_origin,_simulation_plan_sha256\n"
                "simulated," + "a" * 64 + "\n",
                encoding="utf-8",
                newline="\n",
            )
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.check_row_markers(
                    _frame(path),
                    origin="real",
                    object_name=entry["path"],
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID.value,
            )


class ProvenanceHashTests(unittest.TestCase):
    """Design section 5.2 item 2: the hash consistency check."""

    def test_a_tampered_input_reports_hash_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            entry = state["inputs"][0]
            path = project / entry["path"]
            path.write_text("id,score\n1,99\n", encoding="utf-8", newline="\n")
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(
                    state, project, dataset_input_id=entry["id"]
                )
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)
            self.assertEqual(raised.exception.exit_code, 3)


class ProvenanceTrackTests(unittest.TestCase):
    """Design section 5.2 items 1, 4, 7: the track checks."""

    def test_an_evidence_release_may_not_use_a_simulated_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            entry = state["inputs"][0]
            state["inputs"][0]["origin"] = "simulated"
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(
                    state,
                    project,
                    dataset_input_id=entry["id"],
                    release_class="evidence",
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_TRACK_CONFLICT.value,
            )
            self.assertEqual(raised.exception.exit_code, 3)

    def test_a_dataset_outside_the_analysis_track_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            state["tracks"]["analysis"] = {
                "dataset_input_id": "IN-009",
                "origin": "real",
                "provenance_chain": [],
                "simulation_audit_id": None,
                "row_marker": {"column": "_data_origin", "value": "simulated"},
                "checked_at": None,
            }
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(
                    state, project, dataset_input_id=state["inputs"][0]["id"]
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_TRACK_CONFLICT.value,
            )

    def test_an_unknown_origin_cannot_enter_the_analysis_track(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            state = fixtures.state_of(project)
            state["inputs"][0]["origin"] = "unknown"
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(
                    state, project, dataset_input_id=state["inputs"][0]["id"]
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_TRACK_CONFLICT.value,
            )


class ProvenanceAuditTests(unittest.TestCase):
    """Design section 5.2 item 5: the simulation audit chain."""

    def test_an_external_simulated_dataset_without_an_audit_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = fixtures.make_real_project(Path(directory))
            source = Path(directory) / "external.csv"
            source.write_text(
                "_data_origin,_simulation_plan_sha256\n"
                "simulated," + "b" * 64 + "\n",
                encoding="utf-8",
                newline="\n",
            )
            result = commands.inspect_command(
                project, input_path=source, origin="simulated"
            )
            self.assertFalse(result["verified_for_analysis"])
            self.assertTrue(result["warnings"])
            state = fixtures.state_of(project)
            entry = next(
                item for item in state["inputs"] if item["id"] == result["input"]["id"]
            )
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(
                    state, project, dataset_input_id=entry["id"]
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_SIMULATION_UNVERIFIED.value,
            )
            self.assertEqual(raised.exception.exit_code, 3)

    def test_a_tampered_audit_output_hash_reports_audit_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            audit = next(
                item
                for item in state["artifacts"]
                if item["kind"] == "simulation_audit"
            )
            path = project / audit["path"]
            document = json.loads(path.read_text(encoding="utf-8"))
            document["output_sha256"] = "c" * 64
            path.write_text(
                json.dumps(document, ensure_ascii=False, indent=2) + chr(10),
                encoding="utf-8",
                newline="\n",
            )
            state = fixtures.state_of(project)
            with self.assertRaises(MrpError) as raised:
                provenance.verify_dataset(
                    state, project, dataset_input_id=state["inputs"][0]["id"]
                )
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)
            self.assertEqual(raised.exception.exit_code, 3)

    def test_a_tampered_audit_plan_hash_reports_audit_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            audit = next(
                item
                for item in state["artifacts"]
                if item["kind"] == "simulation_audit"
            )
            path = project / audit["path"]
            document = json.loads(path.read_text(encoding="utf-8"))
            document["simulation_plan_sha256"] = "d" * 64
            path.write_text(
                json.dumps(document, ensure_ascii=False, indent=2) + chr(10),
                encoding="utf-8",
                newline="\n",
            )
            state = fixtures.state_of(project)
            for item in state["artifacts"]:
                if item["id"] == audit["id"]:
                    item["sha256"] = _digest(path)
            save_state(project, state)
            entry = state["inputs"][0]
            with self.assertRaises(MrpError) as raised:
                provenance.audit_simulation_chain(
                    state, project, input_entry=entry
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_AUDIT_MISMATCH.value,
            )
            self.assertEqual(raised.exception.exit_code, 3)
            self.assertIn("simulation_plan_sha256", str(raised.exception.details))


class ProvenanceQualityChainTests(unittest.TestCase):
    """Design section 5.2 item 6: the quality chain."""

    def test_the_derived_dataset_keeps_the_row_markers_and_the_chain(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(
                project,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="inputs/IN-002/cleaned.csv",
            )
            result = commands.quality_command(project, plan_id=ids["quality"])
            self.assertEqual(result["output_path"], "inputs/IN-002/cleaned.csv")
            self.assertTrue(result["row_markers_preserved"])
            derived = result["derived_dataset"]
            self.assertEqual(derived["provenance"]["parent_input_id"], "IN-001")
            self.assertEqual(derived["provenance"]["quality_plan_id"], ids["quality"])
            columns = (
                (project / result["output_path"]).read_text(encoding="utf-8")
                .splitlines()[0]
                .split(",")
            )
            self.assertIn("_data_origin", columns)
            self.assertIn("_simulation_plan_sha256", columns)

    def test_a_quality_plan_that_drops_the_markers_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(
                project,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="inputs/IN-002/cleaned.csv",
            )
            _rewrite_quality_plan(
                project,
                ids["quality"],
                operations=[
                    {"type": "drop_missing", "columns": ["_data_origin"]},
                ],
                output_path="inputs/IN-002/cleaned.csv",
            )
            _blank_marker_rows(project)
            before = _snapshot(project)
            with self.assertRaises(MrpError) as raised:
                commands.quality_command(project, plan_id=ids["quality"])
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_ROW_MARKER_INVALID.value,
            )
            self.assertEqual(before, _snapshot(project))

    def test_a_quality_plan_may_not_overwrite_its_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            ids = fixtures.submit_plans(
                project,
                quality_input="inputs/IN-001/simulated-responses.csv",
                quality_output="inputs/IN-001/simulated-responses.csv",
            )
            before = _snapshot(project)
            with self.assertRaises(MrpError) as raised:
                commands.quality_command(project, plan_id=ids["quality"])
            self.assertEqual(raised.exception.code, ErrorCode.PATH_FORBIDDEN.value)
            self.assertEqual(before, _snapshot(project))


class ProvenanceResultBindingTests(unittest.TestCase):
    """Design section 5.2 item 8: the result binding check."""

    def test_an_invalidated_result_may_not_be_referenced(self) -> None:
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
                    "status": "invalidated",
                    "produced_by": {
                        "command": "analyze",
                        "run_id": "RUN-abcdef123456",
                        "app_version": "2.0.0-dev",
                        "plan_id": None,
                    },
                    "inputs": [],
                    "depends_on": [],
                    "provenance": {"track": "real", "origin": "real", "chain": []},
                    "supersedes": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "invalidated_at": "2026-01-02T00:00:00+00:00",
                    "invalidated_by": {
                        "cause": "数据变化",
                        "cause_ref": None,
                        "at": "2026-01-02T00:00:00+00:00",
                    },
                }
            )
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.check_result_bindings(
                    state,
                    artifact_ids=["AR-050"],
                    release_class="evidence",
                    object_name="artifacts/report.md",
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_TRACK_CONFLICT.value,
            )

    def test_a_result_from_the_other_track_may_not_be_referenced(self) -> None:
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
                    "inputs": [],
                    "depends_on": [],
                    "provenance": {
                        "track": "simulated",
                        "origin": "simulated",
                        "chain": [],
                    },
                    "supersedes": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "invalidated_at": None,
                    "invalidated_by": None,
                }
            )
            save_state(project, state)
            with self.assertRaises(MrpError) as raised:
                provenance.check_result_bindings(
                    state,
                    artifact_ids=["AR-050"],
                    release_class="evidence",
                    object_name="artifacts/report.md",
                )
            self.assertEqual(
                raised.exception.code,
                ErrorCode.PROVENANCE_TRACK_CONFLICT.value,
            )


def _frame(path: Path):
    """Read one CSV file into a dataframe."""

    import pandas as pd

    return pd.read_csv(path)


def _digest(path: Path) -> str:
    """Return the SHA-256 digest of one file."""

    from mrp.domain.hashing import sha256_file

    return sha256_file(path)


def _snapshot(project: Path) -> dict[str, str]:
    """Return a digest of every file of a project, for the zero write check."""

    result: dict[str, str] = {}
    for path in sorted(Path(project).rglob("*")):
        if path.is_file() and ".mrp" not in path.parts:
            result[path.relative_to(project).as_posix()] = _digest(path)
    return result


def _blank_marker_rows(project: Path) -> None:
    """Blank the marker values of the simulated dataset.

    The cleaning operation then drops the rows that carry the marker, which
    removes the marker column from the derived dataset.
    """

    state = fixtures.state_of(project)
    entry = state["inputs"][0]
    path = project / entry["path"]
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split(",")
    index = header.index("_data_origin")
    rewritten: list[str] = [lines[0]]
    for line in lines[1:]:
        fields = line.split(",")
        fields[index] = ""
        rewritten.append(",".join(fields))
    path.write_text("\n".join(rewritten) + "\n", encoding="utf-8", newline="\n")
    state["inputs"][0]["sha256"] = _digest(path)
    save_state(project, state)


def _simulated_project(directory: Path) -> Path:
    """Create a project with one simulated dataset and its audit."""

    from tests.v2.engine_helpers import make_project

    project = make_project(Path(directory) / "project", title="模拟轨测试项目")
    ids = fixtures.submit_plans(project)
    result = commands.simulate_command(project, plan_id=ids["simulation"])
    assert result["input"]["id"] == "IN-001"
    return project


def _rewrite_quality_plan(
    project: Path,
    plan_id: str,
    *,
    operations: list[dict[str, object]],
    output_path: str | None = None,
) -> None:
    """Rewrite a submitted quality plan and re-confirm it."""

    state = fixtures.state_of(project)
    plan = next(item for item in state["plans"] if item["id"] == plan_id)
    path = project / plan["path"]
    document = json.loads(path.read_text(encoding="utf-8"))
    document["operations"] = operations
    if output_path is not None:
        document["output"] = output_path
    payload = (
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=False) + chr(10)
    ).encode("utf-8")
    path.write_bytes(payload)
    plan["sha256"] = _digest(path)
    plan["status"] = "proposed"
    plan["decision_id"] = None
    plan["decision_digest"] = None
    save_state(project, state)
    commands.plan_confirm_command(
        project, plan_id=plan_id, decision_id=fixtures.confirm_data_gate(project)
    )


if __name__ == "__main__":
    unittest.main()
