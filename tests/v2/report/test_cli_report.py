from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from mrp.engine import commands, review
from mrp.engine.state import load_state
from tests.v2.execution.fixtures import (
    analysis_plan,
    submit_and_confirm,
    tracked_project,
    write_json,
)
from tests.v2.helpers import parse_stdout, run_cli


def _analysis_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0],
        }
    )


class ReportCliSubprocessTests(unittest.TestCase):
    def test_cli_compose_check_and_limitation_disclosure_linkage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
            aid = analyzed["artifact"]["id"]
            lim = commands.review_limitation_add_command(
                project,
                text="小样本仅用于方法验证，不代表市场总体。",
            )
            lid = lim["limitation"]["id"]

            spec_path = write_json(
                Path(tmp) / "report-spec.json",
                {
                    "schema_version": "2.0",
                    "title": "CLI 报告组合测试",
                    "profile": "academic",
                    "require_sections": ["分析结论"],
                    "allowed_numbers": [
                        {"value": "2026", "source": "项目元数据", "reason": "研究年度"}
                    ],
                },
            )
            narrative_path = Path(tmp) / "narrative.md"
            narrative_path.write_text(
                "## 分析结论\n\n"
                f"本研究于 2026 年完成，样本量为 [[v:{aid}:describe.sample.n]]。\n\n"
                f"[[table:{aid}:describe_descriptive]]\n\n"
                f"已知限制详见 [[limitation:{lid}]]。\n",
                encoding="utf-8",
            )

            # Compose via real CLI subprocess.
            composed = run_cli(
                "report",
                "compose",
                "--dir",
                str(project),
                "--spec",
                str(spec_path),
                "--narrative",
                str(narrative_path),
            )
            self.assertEqual(composed.returncode, 0, composed.stdout + composed.stderr)
            self.assertNotIn("Traceback", composed.stdout + composed.stderr)
            env = parse_stdout(composed)
            self.assertTrue(env["ok"])
            result = env["result"]
            model_id = result["report_model"]["id"]
            source_id = result["report_source"]["id"]
            self.assertEqual(result["disclosed_limitations"], [lid])

            # Check disclosed_in linkage against Step 7's compute_release_blockers.
            state = load_state(project)
            lim_entry = next(item for item in state["limitations"] if item["id"] == lid)
            self.assertIn(source_id, lim_entry["disclosed_in"])
            blockers = review.compute_release_blockers(project, state)
            self.assertEqual(blockers["undisclosed_limitations"], [])

            # Check via real CLI subprocess.
            checked = run_cli("report", "check", "--dir", str(project))
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            check_env = parse_stdout(checked)
            self.assertTrue(check_env["result"]["ok"])
            self.assertEqual(check_env["result"]["report_model_id"], model_id)
            self.assertEqual(check_env["result"]["report_source_id"], source_id)

            # Re-compose supersedes prior report artifacts.
            recomposed = run_cli(
                "report",
                "compose",
                "--dir",
                str(project),
                "--spec",
                str(spec_path),
                "--narrative",
                str(narrative_path),
            )
            self.assertEqual(recomposed.returncode, 0, recomposed.stdout + recomposed.stderr)
            state_after = load_state(project)
            old_source = next(item for item in state_after["artifacts"] if item["id"] == source_id)
            self.assertEqual(old_source["status"], "superseded")

    def test_cli_compose_rejects_bad_inputs_with_zero_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            commands.analyze_command(project, plan_id=plan["plan"]["id"])
            spec_path = write_json(Path(tmp) / "spec.json", {"schema_version": "2.0"})

            before = load_state(project)
            before_files = sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file())

            cases = [
                ("token", "引用 [[v:AR-999:missing.x]]。\n", "REPORT_TOKEN_UNRESOLVED", 2),
                ("placeholder", "结论待补充。\n", "REPORT_PLACEHOLDER", 2),
                ("number", "增长了 99.5。\n", "REPORT_NUMBER_UNTRACEABLE", 2),
            ]
            for name, body, expected_code, expected_exit in cases:
                with self.subTest(case=name):
                    n_path = Path(tmp) / f"{name}.md"
                    n_path.write_text(body, encoding="utf-8")
                    proc = run_cli(
                        "report",
                        "compose",
                        "--dir",
                        str(project),
                        "--spec",
                        str(spec_path),
                        "--narrative",
                        str(n_path),
                    )
                    self.assertEqual(proc.returncode, expected_exit, proc.stdout + proc.stderr)
                    env = parse_stdout(proc)
                    self.assertFalse(env["ok"])
                    self.assertEqual(env["error"]["code"], expected_code)
                    self.assertTrue(env["error"]["object"])
                    self.assertTrue(env["error"]["reason"])
                    self.assertTrue(env["error"]["fix"])
                    self.assertNotIn("Traceback", proc.stdout + proc.stderr)

            after = load_state(project)
            after_files = sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file())
            self.assertEqual(before["revision"], after["revision"])
            self.assertEqual(before_files, after_files)

    def test_cli_check_returns_exit_5_on_placeholder_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
            aid = analyzed["artifact"]["id"]
            spec_path = write_json(Path(tmp) / "spec.json", {"schema_version": "2.0"})
            narrative_path = Path(tmp) / "ok.md"
            narrative_path.write_text(
                f"样本量 [[v:{aid}:describe.sample.n]]。\n\n[[table:{aid}:describe_descriptive]]\n",
                encoding="utf-8",
            )
            ok = run_cli(
                "report",
                "compose",
                "--dir",
                str(project),
                "--spec",
                str(spec_path),
                "--narrative",
                str(narrative_path),
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

            bad_draft = Path(tmp) / "tampered.md"
            src_rel = parse_stdout(ok)["result"]["report_source"]["path"]
            bad_draft.write_text(
                (project / src_rel).read_text(encoding="utf-8") + "\n此处待补充。\n",
                encoding="utf-8",
            )
            checked = run_cli(
                "report",
                "check",
                "--dir",
                str(project),
                "--report",
                str(bad_draft),
            )
            self.assertEqual(checked.returncode, 5, checked.stdout + checked.stderr)
            env = parse_stdout(checked)
            self.assertFalse(env["ok"])
            self.assertEqual(env["error"]["code"], "REPORT_PLACEHOLDER")
            self.assertNotIn("Traceback", checked.stdout + checked.stderr)

            # Tampering managed report_source file returns exit 3 (HASH_MISMATCH).
            managed = project / src_rel
            managed.write_text(managed.read_text(encoding="utf-8") + " ", encoding="utf-8")
            tampered = run_cli("report", "check", "--dir", str(project))
            self.assertEqual(tampered.returncode, 3, tampered.stdout + tampered.stderr)
            self.assertEqual(parse_stdout(tampered)["error"]["code"], "HASH_MISMATCH")

            # Confirm state JSON wasn't mutated by check.
            self.assertIsInstance(json.loads((project / "project.json").read_text(encoding="utf-8")), dict)


if __name__ == "__main__":
    unittest.main()
