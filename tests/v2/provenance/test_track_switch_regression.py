"""Regression: admitting a new analysis dataset must not be checked against the old track."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mrp.engine import commands
from tests.v2.provenance import fixtures


class AnalysisTrackSwitchTests(unittest.TestCase):
    def test_real_dataset_replaces_auto_registered_simulated_analysis_track(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            commands.init_project(project, title="跨轨切换回归", mode="pipeline-test")
            ids = fixtures.submit_plans(project, with_quality=False)
            simulated = commands.simulate_command(project, plan_id=ids["simulation"])
            before = fixtures.state_of(project)
            self.assertEqual(before["tracks"]["mode"], "simulated_rehearsal")
            self.assertEqual(before["tracks"]["analysis"]["dataset_input_id"], simulated["input"]["id"])
            self.assertEqual(before["release"]["release_class"], "rehearsal")

            real_file = root / "real.csv"
            real_file.write_text("id,score\n1,3\n2,4\n", encoding="utf-8", newline="\n")
            inspected = commands.inspect_command(project, input_path=real_file, origin="real")
            real_id = inspected["input"]["id"]
            self.assertNotEqual(real_id, simulated["input"]["id"])
            decision_id = fixtures.confirm_data_gate(project)
            switched = commands.track_set_command(
                project,
                slot="analysis",
                dataset_input_id=real_id,
                decision_id=decision_id,
            )
            self.assertEqual(switched["track_mode"], "separate_tracks")
            self.assertEqual(switched["dataset"]["origin"], "real")
            self.assertEqual(switched["release_class_after"], "evidence")
            after = fixtures.state_of(project)
            self.assertEqual(after["tracks"]["analysis"]["dataset_input_id"], real_id)
            self.assertEqual(after["tracks"]["analysis"]["origin"], "real")
            self.assertEqual(after["tracks"]["rehearsal"]["origin"], "simulated")
            self.assertEqual(after["release"]["release_class"], "evidence")
            refreshed = commands.track_status_command(project)
            self.assertEqual(refreshed["derived_mode"], "separate_tracks")
            self.assertEqual(refreshed["derived_release_class"], "evidence")
            self.assertTrue(any(item["kind"] == "simulation_audit" for item in after["artifacts"]))


if __name__ == "__main__":
    unittest.main()
