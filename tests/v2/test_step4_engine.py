"""Engine level tests for the Step 4 gates, interview, plans and mode.

Design section 12.2 Step 4 lists the acceptance scenarios:

* a gate advances only when its blocking unknown items are resolved;
* an empty answer is refused;
* the round limit blocks new questions but never counts as completion;
* material that already answers a question closes it through satisfied_by;
* a plan that is not confirmed, or that was modified, is refused;
* a mode switch makes the bound review stale;
* the resume view carries every required field.

These tests call the engine directly, the way the Step 3 tests do. The CLI
subprocess error objects are covered in test_cli_step4.py.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands, gates, plans
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import make_project


def write_decision_file(
    directory: Path,
    *args: str,
    gate: str,
    decision: str = "确认该门决定",
    rationale: str = "测试理由",
    topic: str = "测试主题",
) -> Path:
    """Write one decision document and return its path."""

    payload = {
        "topic": topic,
        "decision": decision,
        "rationale": rationale,
        "evidence_refs": [],
    }
    path = Path(directory) / (gate + "-decision.json")
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return path


def confirm_gate(directory: Path, project: Path, gate: str) -> dict:
    """Confirm one gate through the command layer and return the result."""

    path = write_decision_file(directory, gate=gate)
    return commands.gate_confirm_command(
        project, gate=gate, decision_file=path
    )


class GateTests(unittest.TestCase):
    def test_a_gate_without_a_decision_is_not_confirmed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            status = gates.gate_status(state)
            self.assertEqual(len(status), 6)
            self.assertFalse(status["purpose"]["confirmed"])
            self.assertTrue(status["purpose"]["blockers"])
            self.assertEqual(
                status["purpose"]["blockers"][0]["code"],
                ErrorCode.GATE_NOT_CONFIRMED.value,
            )

    def test_confirming_a_gate_makes_it_valid(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            result = confirm_gate(Path(directory), project, "purpose")
            self.assertEqual(result["decision"]["id"], "D-001")
            self.assertTrue(result["gates"]["purpose"]["confirmed"])
            self.assertTrue(result["gates"]["purpose"]["valid"])
            self.assertEqual(result["gates"]["purpose"]["blockers"], [])

    def test_a_dependent_gate_stays_invalid_until_its_dependency_holds(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            result = confirm_gate(Path(directory), project, "design")
            self.assertFalse(result["gates"]["design"]["confirmed"])
            blockers = result["gates"]["design"]["blockers"]
            self.assertTrue(blockers)
            self.assertEqual(blockers[0]["depends_on"], "purpose")

    def test_the_gate_chain_becomes_valid_step_by_step(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            for gate in ("purpose", "design", "data", "method", "inference", "release"):
                result = confirm_gate(Path(directory), project, gate)
                self.assertTrue(result["gates"][gate]["valid"], gate)

    def test_a_decision_without_a_rationale_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            path = write_decision_file(Path(directory), gate="purpose", rationale="  ")
            with self.assertRaises(MrpError) as raised:
                commands.gate_confirm_command(
                    project, gate="purpose", decision_file=path
                )
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            self.assertEqual(raised.exception.exit_code, 2)

    def test_an_unknown_gate_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            path = write_decision_file(Path(directory), gate="purpose")
            with self.assertRaises(MrpError) as raised:
                commands.gate_confirm_command(
                    project, gate="not-a-gate", decision_file=path
                )
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)

    def test_the_machine_enforcement_matrix_covers_every_gate(self) -> None:
        self.assertEqual(set(gates.MACHINE_ENFORCEMENT), set(gates.GATE_ORDER))
        for gate, entry in gates.MACHINE_ENFORCEMENT.items():
            self.assertTrue(entry["enforced"], gate)
            self.assertTrue(entry["judged_by_agent"], gate)

    def test_evidence_hash_mismatch_makes_the_gate_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["inputs"].append(
                {
                    "id": "IN-001",
                    "path": "inputs/data.csv",
                    "sha256": "a" * 64,
                    "bytes": 1,
                    "kind": "dataset",
                    "origin": "real",
                    "row_marker_verified": False,
                    "simulation_audit_id": None,
                    "registered_at": "2026-01-01T00:00:00+00:00",
                }
            )
            save_state(project, state)
            payload = {
                "topic": "t",
                "decision": "d",
                "rationale": "r",
                "evidence_refs": [
                    {"kind": "input", "ref": "IN-001", "sha256": "a" * 64}
                ],
            }
            path = Path(directory) / "decision.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            commands.gate_confirm_command(
                project, gate="purpose", decision_file=path
            )
            state = load_state(project)
            state["inputs"][0]["sha256"] = "b" * 64
            save_state(project, state)
            status = gates.gate_status(load_state(project))
            self.assertFalse(status["purpose"]["confirmed"])
            self.assertEqual(
                status["purpose"]["blockers"][0]["code"], ErrorCode.HASH_MISMATCH.value
            )


class InterviewTests(unittest.TestCase):
    def test_an_open_unknown_blocks_its_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            result = commands.unknown_open_command(
                project,
                gate="design",
                question="抽样框从哪里取得",
                why="决定抽样计划能否执行",
            )
            self.assertEqual(result["unknown"]["id"], "U-001")
            self.assertEqual(result["unknown"]["status"], "open")
            state = load_state(project)
            self.assertEqual(state["interview"]["pending_unknown_id"], "U-001")
            status = gates.gate_status(state)
            self.assertFalse(status["design"]["valid"])
            self.assertEqual(
                status["design"]["blockers"][0]["code"],
                ErrorCode.UNKNOWN_OPEN_BLOCKS_GATE.value,
            )

    def test_resolving_the_unknown_makes_the_gate_advance(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project,
                gate="design",
                question="抽样框从哪里取得",
                why="决定抽样计划能否执行",
            )
            result = commands.unknown_answer_command(
                project,
                unknown_id="U-001",
                answer_summary="使用当地企业名录作为抽样框",
            )
            self.assertEqual(result["unknown"]["status"], "resolved")
            self.assertEqual(
                result["unknown"]["answer_summary"], "使用当地企业名录作为抽样框"
            )
            state = load_state(project)
            self.assertIsNone(state["interview"]["pending_unknown_id"])
            self.assertEqual(state["interview"]["counts"]["total_asked"], 1)

    def test_an_empty_answer_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project,
                gate="design",
                question="问题",
                why="理由",
            )
            with self.assertRaises(MrpError) as raised:
                commands.unknown_answer_command(
                    project, unknown_id="U-001", answer_summary="   "
                )
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)
            state = load_state(project)
            self.assertEqual(state["interview"]["unknowns"][0]["status"], "open")
            self.assertEqual(state["interview"]["pending_unknown_id"], "U-001")

    def test_a_duplicate_question_in_the_same_gate_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project,
                gate="design",
                question="抽样框从哪里取得",
                why="理由",
            )
            commands.unknown_answer_command(
                project, unknown_id="U-001", answer_summary="已回答"
            )
            with self.assertRaises(MrpError) as raised:
                commands.unknown_open_command(
                    project,
                    gate="design",
                    question="抽样框从哪里取得？",
                    why="理由",
                )
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)
            self.assertIn("重复", raised.exception.reason)

    def test_only_one_pending_question_is_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project, gate="design", question="问题一", why="理由"
            )
            with self.assertRaises(MrpError) as raised:
                commands.unknown_open_command(
                    project, gate="data", question="问题二", why="理由"
                )
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)

    def test_material_that_answers_the_question_closes_it_without_asking_again(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project, gate="design", question="样本量是多少", why="决定抽样计划"
            )
            result = commands.unknown_answer_command(
                project,
                unknown_id="U-001",
                answer_summary="已有抽样计划给出 400",
                satisfied_by="plans/sampling-plan.json",
            )
            self.assertEqual(result["unknown"]["status"], "resolved")
            self.assertEqual(result["unknown"]["satisfied_by"], "plans/sampling-plan.json")

    def test_waiving_records_the_reason_and_frees_the_pending_slot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project, gate="design", question="问题", why="理由"
            )
            result = commands.unknown_waive_command(
                project, unknown_id="U-001", reason="用户明确表示本次不采集"
            )
            self.assertEqual(result["unknown"]["status"], "waived")
            self.assertEqual(
                result["unknown"]["answer_summary"], "用户明确表示本次不采集"
            )
            state = load_state(project)
            self.assertIsNone(state["interview"]["pending_unknown_id"])

    def test_a_skip_without_a_reason_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project, gate="design", question="问题", why="理由"
            )
            with self.assertRaises(MrpError) as raised:
                commands.unknown_waive_command(
                    project, unknown_id="U-001", reason="  "
                )
            self.assertEqual(raised.exception.code, ErrorCode.INVALID_ARGUMENT.value)


class InterviewLimitTests(unittest.TestCase):
    def test_the_limit_blocks_new_questions_without_completing_anything(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["interview"]["limits"] = {"total": 2, "per_gate": 1}
            save_state(project, state)
            commands.unknown_open_command(
                project, gate="design", question="问题一", why="理由"
            )
            commands.unknown_answer_command(
                project, unknown_id="U-001", answer_summary="已回答"
            )
            with self.assertRaises(MrpError) as raised:
                commands.unknown_open_command(
                    project, gate="design", question="问题二", why="理由"
                )
            self.assertEqual(
                raised.exception.code, ErrorCode.INTERVIEW_LIMIT_REACHED.value
            )
            self.assertEqual(raised.exception.exit_code, 3)
            state = load_state(project)
            self.assertTrue(state["interview"]["limit_hit"])
            self.assertEqual(state["interview"]["unknowns"][0]["status"], "resolved")
            self.assertEqual(len(state["interview"]["unknowns"]), 1)

    def test_the_limit_does_not_confirm_any_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            state = load_state(project)
            state["interview"]["limits"] = {"total": 1, "per_gate": 1}
            save_state(project, state)
            commands.unknown_open_command(
                project, gate="design", question="问题", why="理由"
            )
            with self.assertRaises(MrpError):
                commands.unknown_open_command(
                    project, gate="data", question="另一个问题", why="理由"
                )
            status = gates.gate_status(load_state(project))
            self.assertFalse(status["design"]["confirmed"])
            self.assertFalse(status["data"]["confirmed"])


class PlanTests(unittest.TestCase):
    def _analysis_plan(self, directory: Path) -> Path:
        payload = {
            "schema_version": "2.0",
            "status": "proposed",
            "input": "inputs/data.csv",
            "methods": [
                {
                    "id": "desc",
                    "type": "descriptive",
                    "variables": ["x"],
                    "rationale": "描述分布。",
                }
            ],
            "inference_scope": "仅描述性结论。",
            "confirmed_at": "2026-12-19T00:00:00Z",
        }
        path = Path(directory) / "analysis-plan.json"
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
        )
        return path

    def test_submit_registers_a_versioned_plan_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            source = self._analysis_plan(Path(directory))
            result = commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            self.assertEqual(result["plan"]["id"], "PL-001")
            self.assertEqual(result["plan"]["version"], 1)
            self.assertEqual(result["plan"]["status"], "proposed")
            self.assertEqual(result["path"], "plans/PL-001-analysis-v1.json")
            self.assertTrue((project / result["path"]).is_file())

    def test_a_second_submit_creates_a_new_version(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            source = self._analysis_plan(Path(directory))
            commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            second = commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            self.assertEqual(second["plan"]["id"], "PL-002")
            self.assertEqual(second["plan"]["version"], 2)
            self.assertEqual(second["path"], "plans/PL-002-analysis-v2.json")

    def test_an_unconfirmed_plan_is_refused_for_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            source = self._analysis_plan(Path(directory))
            commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            state = load_state(project)
            with self.assertRaises(MrpError) as raised:
                plans.require_confirmed_plan(state, "PL-001", project)
            self.assertEqual(
                raised.exception.code, ErrorCode.PLAN_NOT_CONFIRMED.value
            )
            self.assertEqual(raised.exception.exit_code, 3)

    def test_confirming_binds_the_plan_to_the_governing_gate_decision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            source = self._analysis_plan(Path(directory))
            commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            for gate in ("purpose", "design", "data", "method"):
                confirm_gate(Path(directory), project, gate)
            result = commands.plan_confirm_command(
                project, plan_id="PL-001", decision_id="D-004"
            )
            self.assertEqual(result["plan"]["status"], "confirmed")
            self.assertEqual(result["plan"]["decision_id"], "D-004")
            self.assertEqual(result["gate"], "method")

    def test_confirming_with_a_decision_of_another_gate_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            source = self._analysis_plan(Path(directory))
            commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            confirm_gate(Path(directory), project, "purpose")
            with self.assertRaises(MrpError) as raised:
                commands.plan_confirm_command(
                    project, plan_id="PL-001", decision_id="D-001"
                )
            self.assertEqual(
                raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value
            )

    def test_a_modified_plan_file_is_refused_as_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            source = self._analysis_plan(Path(directory))
            result = commands.plan_submit_command(
                project, plan_type="analysis", plan_file=source
            )
            for gate in ("purpose", "design", "data", "method"):
                confirm_gate(Path(directory), project, gate)
            commands.plan_confirm_command(
                project, plan_id="PL-001", decision_id="D-004"
            )
            stored = project / result["path"]
            stored.write_text(
                json.dumps({"schema_version": "2.0", "status": "confirmed"}),
                encoding="utf-8",
            )
            state = load_state(project)
            with self.assertRaises(MrpError) as raised:
                plans.require_confirmed_plan(state, "PL-001", project)
            self.assertEqual(raised.exception.code, ErrorCode.PLAN_STALE.value)
            self.assertEqual(raised.exception.exit_code, 3)

    def test_a_plan_with_an_unknown_field_is_refused_on_submit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            payload = {
                "schema_version": "2.0",
                "status": "proposed",
                "input": "inputs/data.csv",
                "methods": [{"id": "d", "type": "descriptive", "rationale": "r"}],
                "inference_scope": "s",
                "confirmed_at": "2026-12-19T00:00:00Z",
                "surprise_field": 1,
            }
            source = Path(directory) / "bad-plan.json"
            source.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                commands.plan_submit_command(
                    project, plan_type="analysis", plan_file=source
                )
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)
            self.assertEqual(raised.exception.exit_code, 2)


    def test_the_decision_file_accepts_the_design_field_name(self) -> None:
        """The decision file accepts both rationale and the design example name."""

        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            payload = {
                "topic": "研究用途",
                "decision": "用于课程研究",
                "reason": "课程要求",
            }
            path = Path(directory) / "decision.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            result = commands.gate_confirm_command(
                project, gate="purpose", decision_file=path
            )
            self.assertEqual(result["decision"]["rationale"], "课程要求")


class ModeTests(unittest.TestCase):
    def test_preview_writes_no_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            before = sorted(item.name for item in project.iterdir())
            result = commands.mode_preview_command(project, target_mode="design")
            after = sorted(item.name for item in project.iterdir())
            self.assertEqual(before, after)
            self.assertFalse(result["writes_files"])
            self.assertEqual(result["from_mode"], "analyze")
            self.assertEqual(result["to_mode"], "design")
            self.assertTrue(result["changed"])

    def test_preview_reports_the_deliverable_change(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            result = commands.mode_preview_command(project, target_mode="design")
            self.assertIn("report_docx", result["deliverables"]["removed"])
            self.assertIn("questionnaire_docx", result["deliverables"]["added"])

    def test_switch_requires_a_confirmed_purpose_decision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            with self.assertRaises(MrpError) as raised:
                commands.mode_switch_command(
                    project, target_mode="design", decision_id="D-001"
                )
            self.assertEqual(
                raised.exception.code, ErrorCode.GATE_NOT_CONFIRMED.value
            )

    def test_switch_appends_the_mode_history(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            confirm_gate(Path(directory), project, "purpose")
            result = commands.mode_switch_command(
                project, target_mode="design", decision_id="D-001"
            )
            self.assertEqual(result["from_mode"], "analyze")
            self.assertEqual(result["to_mode"], "design")
            state = load_state(project)
            self.assertEqual(state["mode"], "design")
            self.assertEqual(len(state["mode_history"]), 2)
            self.assertEqual(state["mode_history"][-1]["decision_id"], "D-001")

    def test_switch_makes_the_bound_review_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            confirm_gate(Path(directory), project, "purpose")
            state = load_state(project)
            report = project / "deliverables" / "report.docx"
            report.write_bytes(b"docx")
            state["artifacts"].append(
                {
                    "id": "AR-001",
                    "kind": "report_docx",
                    "path": "deliverables/report.docx",
                    "sha256": "a" * 64,
                    "bytes": 4,
                    "status": "succeeded",
                    "produced_by": {
                        "command": "render",
                        "run_id": "RUN-abcdef123456",
                        "app_version": "2.0.0-dev",
                        "plan_id": None,
                    },
                    "inputs": [],
                    "depends_on": [],
                    "provenance": {"track": "none", "origin": None, "chain": []},
                    "supersedes": None,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "invalidated_at": None,
                    "invalidated_by": None,
                }
            )
            state["reviews"].append(
                {
                    "id": "RV-001",
                    "sequence": 1,
                    "kind": "initial",
                    "subject": {
                        "artifacts": [
                            {"ref": "AR-001", "sha256": "a" * 64}
                        ],
                        "snapshot_sha256": "1" * 64,
                    },
                    "status": "completed",
                    "outcome": "passed",
                    "findings_ref": None,
                    "coverage": {"lenses": ["integrity"], "reviewer": "tester"},
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "completed_at": "2026-01-01T01:00:00+00:00",
                }
            )
            state["release"]["primary_deliverable_ids"] = ["AR-001"]
            save_state(project, state)
            result = commands.mode_switch_command(
                project, target_mode="design", decision_id="D-001"
            )
            self.assertIn("RV-001", result["stale_reviews"])
            state = load_state(project)
            self.assertEqual(state["reviews"][0]["status"], "stale")
            self.assertEqual(state["artifacts"][0]["status"], "invalidated")
            self.assertEqual(state["release"]["primary_deliverable_ids"], [])

    def test_switch_keeps_every_history_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            confirm_gate(Path(directory), project, "purpose")
            report = project / "deliverables" / "report.docx"
            report.write_bytes(b"docx")
            commands.mode_switch_command(
                project, target_mode="design", decision_id="D-001"
            )
            self.assertTrue(report.is_file())


class ResumeViewTests(unittest.TestCase):
    def test_the_resume_view_carries_every_required_field(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            confirm_gate(Path(directory), project, "purpose")
            commands.unknown_open_command(
                project, gate="design", question="问题", why="理由"
            )
            view = commands.resume_project(project)
            self.assertEqual(view["project"]["mode"], "analyze")
            self.assertEqual(view["release"]["status"], "draft")
            self.assertIn("tracks", view)
            self.assertEqual(len(view["gates"]), 6)
            self.assertTrue(view["gates"]["purpose"]["confirmed"])
            self.assertFalse(view["gates"]["design"]["confirmed"])
            self.assertIsNotNone(view["interview"]["pending_unknown"])
            self.assertEqual(view["interview"]["pending_unknown"]["id"], "U-001")
            self.assertIn("resolved", view["interview"])
            self.assertIn("waived", view["interview"])
            self.assertIn("invalidated_artifacts", view)
            self.assertIn("integrity_problems", view)
            self.assertIn("stale_reviews", view)
            self.assertIn("reviews", view)
            self.assertIn("limitations", view)
            self.assertIn("pending_transactions", view)
            self.assertTrue(view["next_actions"])

    def test_next_actions_name_the_pending_question_and_the_missing_gates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            commands.unknown_open_command(
                project, gate="design", question="问题", why="理由"
            )
            view = commands.resume_project(project)
            commands_text = json.dumps(view["next_actions"], ensure_ascii=False)
            self.assertIn("mrp unknown answer", commands_text)
            self.assertIn("mrp gate confirm", commands_text)

    def test_the_resume_view_lists_the_machine_enforcement_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            view = commands.resume_project(project)
            self.assertEqual(set(view["gate_matrix"]), set(gates.GATE_ORDER))


if __name__ == "__main__":
    unittest.main()
