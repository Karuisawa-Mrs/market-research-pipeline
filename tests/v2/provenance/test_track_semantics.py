"""The track semantics of design section 5.1.

The release class follows the data track, not the project mode. Step 4
deliberately kept the release class stable across a mode switch, and this
step must not turn that around: a mode switch never changes the track and
therefore never changes the release class.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mrp.engine import commands, tracks
from tests.v2.provenance import fixtures


class ReleaseClassTests(unittest.TestCase):
    """The release class is derived from the data track."""

    def test_a_real_analysis_track_means_an_evidence_release(self) -> None:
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
            self.assertEqual(state["release"]["release_class"], "evidence")
            self.assertEqual(tracks.derive_release_class(state), "evidence")

    def test_a_simulated_track_means_a_rehearsal_release(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = _simulated_project(Path(directory))
            state = fixtures.state_of(project)
            self.assertEqual(state["release"]["release_class"], "rehearsal")
            self.assertEqual(tracks.derive_release_class(state), "rehearsal")

    def test_a_mode_switch_does_not_change_the_release_class(self) -> None:
        """The project mode is not the data track, so it changes nothing here."""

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
            self.assertEqual(state["release"]["release_class"], "evidence")
            purpose_id = fixtures.confirm_gate(project, "purpose")
            result = commands.mode_switch_command(
                project, target_mode="analyze", decision_id=purpose_id
            )
            self.assertFalse(result["preview"]["release_class"]["changes"])
            state = fixtures.state_of(project)
            self.assertEqual(state["release"]["release_class"], "evidence")
            self.assertEqual(state["tracks"]["mode"], "real")


class TrackSlotTests(unittest.TestCase):
    """The two track slots never merge."""

    def test_the_rehearsal_track_does_not_overwrite_the_analysis_track(self) -> None:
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
            self.assertIsNotNone(state["tracks"]["analysis"])
            self.assertIsNone(state["tracks"]["rehearsal"])


def _simulated_project(directory: Path) -> Path:
    """Create a project with one simulated dataset and its audit."""

    from tests.v2.engine_helpers import make_project

    root = Path(directory).resolve()
    project = make_project(root / "project", title="模拟轨测试项目")
    ids = fixtures.submit_plans(project)
    commands.simulate_command(project, plan_id=ids["simulation"])
    return project


if __name__ == "__main__":
    unittest.main()
