"""CLI subprocess tests for the Step 7 review command surface."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.hashing import sha256_bytes
from mrp.engine import registry
from mrp.engine.state import load_state, save_state
from tests.v2.helpers import parse_stdout, run_cli


def _setup_project(root: Path) -> tuple[Path, dict, dict]:
    project = root / "project"
    init = run_cli("init", "--dir", str(project), "--title", "评审CLI测试", "--mode", "full-survey")
    assert init.returncode == 0, init.stdout + init.stderr

    report_path = project / "deliverables" / "report.docx"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_bytes = b"report-v1"
    report_path.write_bytes(report_bytes)

    state = load_state(project)
    artifact = registry.register_artifact(
        state,
        kind="report_docx",
        relative_path="deliverables/report.docx",
        sha256=sha256_bytes(report_bytes),
        bytes_count=len(report_bytes),
        command="render",
    )
    state["release"]["primary_deliverable_ids"] = [artifact["id"]]
    decision = registry.register_decision(
        state,
        gate="release",
        topic="limitation",
        decision="接受限制",
        rationale="已在研究边界中说明",
    )
    save_state(project, state)
    return project, artifact, decision


class ReviewCliSubprocessTests(unittest.TestCase):
    def test_submit_revise_recheck_status_flow_via_cli(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, artifact, decision = _setup_project(Path(directory))

            lim = run_cli(
                "review",
                "limitation-add",
                "--dir",
                str(project),
                "--text",
                "样本覆盖单一城市",
                "--decision",
                decision["id"],
            )
            self.assertEqual(lim.returncode, 0, lim.stdout + lim.stderr)
            lim_id = parse_stdout(lim)["result"]["limitation"]["id"]

            findings1 = project / "drafts" / "f1.json"
            findings1.parent.mkdir(parents=True, exist_ok=True)
            findings1.write_text(
                json.dumps(
                    {
                        "coverage": {"lenses": ["reporting"], "reviewer": "qa-agent"},
                        "issues": [
                            {
                                "id": "F-001",
                                "lens": "reporting",
                                "severity": "major",
                                "finding": "未注明样本城市边界",
                                "evidence": "report.docx 摘要",
                                "consequence": "存在外推误读风险",
                                "required_action": "补充说明或走 accepted_limitation",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            sub = run_cli("review", "submit", "--dir", str(project), "--file", str(findings1))
            self.assertEqual(sub.returncode, 0, sub.stdout + sub.stderr)
            sub_env = parse_stdout(sub)
            self.assertTrue(sub_env["ok"])
            self.assertEqual(sub_env["result"]["outcome"], "changes_required")
            rv_id = sub_env["result"]["review"]["id"]

            # Missing limitation_id fails cleanly with structured error and zero traceback
            bad_rev = project / "drafts" / "rev_bad.json"
            bad_rev.write_text(
                json.dumps(
                    {
                        "review_id": rv_id,
                        "items": [
                            {
                                "issue_id": "F-001",
                                "action": "接受限制",
                                "status": "accepted_limitation",
                                "reason": "研究周期所限",
                                "user_decision_id": decision["id"],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            bad_res = run_cli("review", "revise", "--dir", str(project), "--file", str(bad_rev))
            self.assertEqual(bad_res.returncode, 2, bad_res.stdout + bad_res.stderr)
            bad_env = parse_stdout(bad_res)
            self.assertFalse(bad_env["ok"])
            self.assertEqual(bad_env["error"]["code"], "SCHEMA_INVALID")
            self.assertNotIn("Traceback", bad_res.stdout + bad_res.stderr)

            good_rev = project / "drafts" / "rev_ok.json"
            good_rev.write_text(
                json.dumps(
                    {
                        "review_id": rv_id,
                        "items": [
                            {
                                "issue_id": "F-001",
                                "action": "接受为限制项",
                                "status": "accepted_limitation",
                                "reason": "研究周期所限",
                                "user_decision_id": decision["id"],
                                "limitation_id": lim_id,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rev_res = run_cli("review", "revise", "--dir", str(project), "--file", str(good_rev))
            self.assertEqual(rev_res.returncode, 0, rev_res.stdout + rev_res.stderr)
            self.assertEqual(parse_stdout(rev_res)["result"]["remaining_blockers"], [])

            # Recheck with a new major id reopens instead of failing
            findings2 = project / "drafts" / "f2.json"
            findings2.write_text(
                json.dumps(
                    {
                        "coverage": {"lenses": ["integrity"], "reviewer": "qa-agent"},
                        "issues": [
                            {
                                "id": "F-002",
                                "lens": "integrity",
                                "severity": "major",
                                "finding": "表 1 样本量标注不一致",
                                "evidence": "report.docx 表 1",
                                "consequence": "数值口径混淆",
                                "required_action": "统一样本量标注",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rc = run_cli(
                "review",
                "recheck",
                "--dir",
                str(project),
                "--file",
                str(findings2),
                "--subject",
                artifact["id"],
            )
            self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
            self.assertEqual(parse_stdout(rc)["result"]["outcome"], "reopened")

            st = run_cli("review", "status", "--dir", str(project))
            self.assertEqual(st.returncode, 0, st.stdout + st.stderr)
            st_env = parse_stdout(st)
            self.assertFalse(st_env["result"]["release_check"]["ok"])
            self.assertEqual(len(st_env["result"]["reviews"]), 2)
            self.assertNotIn("Traceback", st.stdout + st.stderr)

    def test_recheck_without_initial_review_exits_3(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, _, _ = _setup_project(Path(directory))
            f = project / "drafts" / "f.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(
                json.dumps(
                    {
                        "coverage": {"lenses": ["reporting"], "reviewer": "qa-agent"},
                        "issues": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rc = run_cli("review", "recheck", "--dir", str(project), "--file", str(f))
            self.assertEqual(rc.returncode, 3, rc.stdout + rc.stderr)
            env = parse_stdout(rc)
            self.assertFalse(env["ok"])
            self.assertEqual(env["error"]["code"], "STATE_CONFLICT")
            self.assertNotIn("Traceback", rc.stdout + rc.stderr)

    def test_revision_hash_mismatch_exits_3(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project, artifact, _ = _setup_project(Path(directory))
            f1 = project / "drafts" / "f1.json"
            f1.parent.mkdir(parents=True, exist_ok=True)
            f1.write_text(
                json.dumps(
                    {
                        "coverage": {"lenses": ["reporting"], "reviewer": "qa-agent"},
                        "issues": [
                            {
                                "id": "F-001",
                                "lens": "reporting",
                                "severity": "major",
                                "finding": "需要核对哈希",
                                "evidence": "report.docx",
                                "consequence": "证据链断裂",
                                "required_action": "补充真实哈希",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            sub = run_cli("review", "submit", "--dir", str(project), "--file", str(f1))
            rv_id = parse_stdout(sub)["result"]["review"]["id"]

            rev = project / "drafts" / "rev.json"
            rev.write_text(
                json.dumps(
                    {
                        "review_id": rv_id,
                        "items": [
                            {
                                "issue_id": "F-001",
                                "action": "伪造哈希测试",
                                "status": "completed",
                                "changed_artifacts": [
                                    {
                                        "ref": artifact["id"],
                                        "before_sha256": artifact["sha256"],
                                        "after_sha256": "1" * 64,
                                    }
                                ],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = run_cli("review", "revise", "--dir", str(project), "--file", str(rev))
            self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
            self.assertEqual(parse_stdout(res)["error"]["code"], "HASH_MISMATCH")
            self.assertNotIn("Traceback", res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
