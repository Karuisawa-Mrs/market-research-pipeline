"""Command behaviour of the v2 engine.

Design section 12.2 spreads the command behaviour over several modules:
`core` carries the project, gate, interview, plan and mode commands of
Steps 3 and 4, and `data` carries the inspect, track, quality and simulate
commands of Step 5.

The package re-exports the whole surface, so `from mrp.engine import commands`
keeps working for the callers that already exist.
"""

from __future__ import annotations

from mrp.engine.commands.analyze import analyze_command
from mrp.engine.commands.core import (
    gate_confirm_command,
    gate_status_command,
    init_project,
    mode_preview_command,
    mode_switch_command,
    plan_confirm_command,
    plan_list_command,
    plan_submit_command,
    resume_project,
    unknown_answer_command,
    unknown_list_command,
    unknown_open_command,
    unknown_waive_command,
    validate_project,
)
from mrp.engine.commands.data import (
    inspect_command,
    quality_command,
    simulate_command,
    track_set_command,
    track_status_command,
)
from mrp.engine.commands.forecast import forecast_command
from mrp.engine.commands.release import finalize_command
from mrp.engine.commands.render import layout_check_command, render_command
from mrp.engine.commands.report import report_check_command, report_compose_command
from mrp.engine.commands.review import (
    review_limitation_add_command,
    review_recheck_command,
    review_revise_command,
    review_status_command,
    review_submit_command,
)
from mrp.engine.fixtures import fixture_command
from mrp.engine.skill import validate_skill

__all__ = [
    "analyze_command",
    "finalize_command",
    "fixture_command",
    "forecast_command",
    "gate_confirm_command",
    "gate_status_command",
    "init_project",
    "inspect_command",
    "layout_check_command",
    "mode_preview_command",
    "mode_switch_command",
    "plan_confirm_command",
    "plan_list_command",
    "plan_submit_command",
    "quality_command",
    "render_command",
    "report_check_command",
    "report_compose_command",
    "resume_project",
    "review_limitation_add_command",
    "review_recheck_command",
    "review_revise_command",
    "review_status_command",
    "review_submit_command",
    "simulate_command",
    "track_set_command",
    "track_status_command",
    "unknown_answer_command",
    "unknown_list_command",
    "unknown_open_command",
    "unknown_waive_command",
    "validate_project",
    "validate_skill",
]
