"""Unit and fault-injection tests for the v2 review evidence chain (design §6, §10.3)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.hashing import sha256_bytes, subject_snapshot_sha256
from mrp.engine import invalidation, manifest, registry
from mrp.engine.commands.review import (
    review_limitation_add_command,
    review_recheck_command,
    review_revise_command,
    review_status_command,
    review_submit_command,
)
from mrp.engine.state import load_state, save_state
from tests.v2.engine_helpers import make_project


def _write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _add_artifact(
    project: Path,
    *,
    kind: str = "report_docx",
    relative_path: str = "deliverables/report.docx",
    content: bytes = b"report-v1",
    supersedes: str | None = None,
    primary: bool = True,
    status: str = "succeeded",
) -> dict:
    target = project / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    state = load_state(project)
    record = registry.register_artifact(
        state,
        kind=kind,
        relative_path=relative_path,
        sha256=sha256_bytes(content),
        bytes_count=len(content),
        command="render",
        supersedes=supersedes,
        status=status,
    )
    if primary:
        state["release"]["primary_deliverable_ids"] = [record["id"]]
    save_state(project, state)
    return record


def _add_decision(project: Path, *, gate: str = "release", status: str = "active") -> dict:
    state = load_state(project)
    record = registry.register_decision(
        state,
        gate=gate,
        topic=gate,
        decision="接受该限制并写入报告",
        rationale="样本边界限制已披露且不影响核心描述统计",
    )
    record["status"] = status
    save_state(project, state)
    return record


def _findings(
    issues: list[dict] | None = None,
    *,
    lenses: list[str] | None = None,
    reviewer: str = "independent-reviewer",
    method: str | None = "substantive-review",
    subject: dict | None = None,
) -> dict:
    coverage: dict = {
        "lenses": lenses if lenses is not None else ["reporting", "integrity"],
        "reviewer": reviewer,
    }
    if method is not None:
        coverage["method"] = method
    payload: dict = {
        "coverage": coverage,
        "issues": issues if issues is not None else [],
    }
    if subject is not None:
        payload["subject"] = subject
    return payload


def _issue(
    issue_id: str,
    *,
    severity: str = "major",
    lens: str = "reporting",
    finding: str = "结论超出样本外推边界",
) -> dict:
    return {
        "id": issue_id,
        "lens": lens,
        "severity": severity,
        "finding": finding,
        "evidence": "deliverables/report.docx 第 3 节",
        "consequence": "读者可能误解样本外推范围",
        "required_action": "补充样本范围限定或走 accepted_limitation 流程",
    }


class ReviewEngineTests(unittest.TestCase):
    def test_clean_initial_review_passes_in_one_round(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            artifact = _add_artifact(project)
            findings_path = _write_json(project / "drafts" / "f1.json", _findings([]))

            res = review_submit_command(project, findings_file=findings_path)
            self.assertEqual(res["outcome"], "passed")
            self.assertEqual(res["review"]["sequence"], 1)
            self.assertEqual(res["review"]["kind"], "initial")
            self.assertEqual(res["review"]["status"], "completed")
            self.assertEqual(res["review"]["coverage"]["method"], "substantive-review")
            self.assertEqual(
                res["review"]["subject"]["artifacts"],
                [{"ref": artifact["id"], "sha256": artifact["sha256"]}],
            )
            self.assertTrue((project / res["findings_path"]).is_file())

            status = review_status_command(project)
            self.assertTrue(status["release_check"]["ok"])
            self.assertEqual(status["stale_detected"], [])

    def test_minor_only_initial_review_passes_without_recheck(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            _add_artifact(project)
            findings_path = _write_json(
                project / "drafts" / "f1.json",
                _findings([_issue("F-001", severity="minor", finding="图注标点统一")]),
            )
            res = review_submit_command(project, findings_file=findings_path)
            self.assertEqual(res["outcome"], "passed")
            self.assertEqual(res["blockers"], [])

    def test_missing_coverage_or_required_fields_rejected_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            _add_artifact(project)
            before_state = (project / "project.json").read_text(encoding="utf-8")

            bad_coverage = _write_json(
                project / "drafts" / "bad1.json",
                _findings([], lenses=[]),
            )
            with self.assertRaises(MrpError) as raised:
                review_submit_command(project, findings_file=bad_coverage)
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)

            incomplete = _issue("F-001")
            del incomplete["evidence"]
            bad_issue = _write_json(
                project / "drafts" / "bad2.json",
                _findings([incomplete]),
            )
            with self.assertRaises(MrpError) as raised:
                review_submit_command(project, findings_file=bad_issue)
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)

            dup_issue = _write_json(
                project / "drafts" / "bad3.json",
                _findings([_issue("F-001"), _issue("F-001", severity="minor")]),
            )
            with self.assertRaises(MrpError) as raised:
                review_submit_command(project, findings_file=dup_issue)
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)

            self.assertEqual((project / "project.json").read_text(encoding="utf-8"), before_state)
            self.assertFalse(list((project / "reviews").glob("*.json")))

    def test_empty_primary_subject_and_explicit_artifact_subject(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            artifact = _add_artifact(project, primary=False)
            findings_path = _write_json(project / "drafts" / "f1.json", _findings([]))

            with self.assertRaises(MrpError) as raised:
                review_submit_command(project, findings_file=findings_path)
            self.assertEqual(raised.exception.code, ErrorCode.STATE_CONFLICT.value)

            res = review_submit_command(
                project, findings_file=findings_path, subject=artifact["id"]
            )
            self.assertEqual(res["outcome"], "passed")
            self.assertEqual(res["review"]["subject"]["artifacts"][0]["ref"], artifact["id"])

    def test_mismatched_supplied_subject_snapshot_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            artifact = _add_artifact(project)
            wrong_entries = [{"ref": artifact["id"], "sha256": "0" * 64}]
            bad_subject = {
                "artifacts": wrong_entries,
                "snapshot_sha256": subject_snapshot_sha256(wrong_entries),
            }
            findings_path = _write_json(
                project / "drafts" / "f1.json", _findings([], subject=bad_subject)
            )
            with self.assertRaises(MrpError) as raised:
                review_submit_command(project, findings_file=findings_path)
            self.assertEqual(raised.exception.code, ErrorCode.REVIEW_SUBJECT_STALE.value)

    def test_tampered_superseded_or_new_primary_marks_review_stale(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            art1 = _add_artifact(project, content=b"v1")
            findings_path = _write_json(project / "drafts" / "f1.json", _findings([]))
            review_submit_command(project, findings_file=findings_path)

            # 1) Disk tampering
            (project / art1["path"]).write_bytes(b"tampered")
            status = review_status_command(project)
            self.assertFalse(status["release_check"]["ok"])
            self.assertEqual(
                status["release_check"]["blockers"][0]["code"],
                ErrorCode.REVIEW_SUBJECT_STALE.value,
            )

            # Restore and add a second primary deliverable not covered by snapshot
            (project / art1["path"]).write_bytes(b"v1")
            art2 = _add_artifact(
                project,
                kind="sampling_docx",
                relative_path="deliverables/sampling.docx",
                content=b"sampling",
                primary=False,
            )
            state = load_state(project)
            state["release"]["primary_deliverable_ids"].append(art2["id"])
            save_state(project, state)
            status2 = review_status_command(project)
            self.assertFalse(status2["release_check"]["ok"])
            self.assertTrue(
                any("未覆盖" in b["reason"] for b in status2["release_check"]["blockers"])
            )

            # Supersede art1 -> stale_reviews_for_snapshot_change detects superseded
            state = load_state(project)
            state["release"]["primary_deliverable_ids"] = [art1["id"]]
            save_state(project, state)
            _add_artifact(
                project,
                relative_path="deliverables/report-v2.docx",
                content=b"v2",
                supersedes=art1["id"],
            )
            state = load_state(project)
            stale = invalidation.stale_reviews_for_snapshot_change(state)
            self.assertEqual(stale, ["RV-001"])

    def test_revise_completed_with_verified_hashes_and_recheck_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            art1 = _add_artifact(project, content=b"report-v1")
            f1 = _write_json(project / "drafts" / "f1.json", _findings([_issue("F-001")]))
            sub = review_submit_command(project, findings_file=f1)
            self.assertEqual(sub["outcome"], "changes_required")

            # Produce revised artifact superseding art1 -> RV-001 becomes stale, still revisable
            art2 = _add_artifact(
                project,
                relative_path="deliverables/report-v2.docx",
                content=b"report-v2",
                supersedes=art1["id"],
            )
            rev_path = _write_json(
                project / "drafts" / "rev1.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "重写结论并补充边界说明",
                            "status": "completed",
                            "changed_artifacts": [
                                {
                                    "ref": art2["id"],
                                    "before_sha256": art1["sha256"],
                                    "after_sha256": art2["sha256"],
                                }
                            ],
                            "evidence": "已重渲染 deliverables/report-v2.docx",
                        }
                    ],
                },
            )
            rev = review_revise_command(project, revision_file=rev_path)
            self.assertEqual(rev["remaining_blockers"], [])
            self.assertEqual(len(rev["verified_changes"]), 1)

            f2 = _write_json(project / "drafts" / "f2.json", _findings([]))
            recheck = review_recheck_command(project, findings_file=f2)
            self.assertEqual(recheck["outcome"], "passed")
            self.assertEqual(recheck["review"]["sequence"], 2)
            self.assertEqual(recheck["superseded_reviews"], [sub["review"]["id"]])

            state = load_state(project)
            self.assertEqual(state["reviews"][0]["status"], "superseded")
            self.assertEqual(manifest.stale_release_reasons(state), ["尚未登记 manifest 产物"])
            self.assertTrue(review_status_command(project)["release_check"]["ok"])

    def test_revision_rejects_bad_artifact_hashes_and_empty_completed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            art1 = _add_artifact(project, content=b"report-v1")
            f1 = _write_json(project / "drafts" / "f1.json", _findings([_issue("F-001")]))
            sub = review_submit_command(project, findings_file=f1)
            before_state = (project / "project.json").read_text(encoding="utf-8")

            bad_after = _write_json(
                project / "drafts" / "rev_bad_after.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "fix",
                            "status": "completed",
                            "changed_artifacts": [
                                {
                                    "ref": art1["id"],
                                    "before_sha256": art1["sha256"],
                                    "after_sha256": "f" * 64,
                                }
                            ],
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError) as raised:
                review_revise_command(project, revision_file=bad_after)
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)

            bad_before = _write_json(
                project / "drafts" / "rev_bad_before.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "fix",
                            "status": "completed",
                            "changed_artifacts": [
                                {
                                    "ref": art1["id"],
                                    "before_sha256": "e" * 64,
                                    "after_sha256": art1["sha256"],
                                }
                            ],
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError) as raised:
                review_revise_command(project, revision_file=bad_before)
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)

            no_evidence = _write_json(
                project / "drafts" / "rev_no_ev.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "声称已修改但无凭证",
                            "status": "completed",
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError) as raised:
                review_revise_command(project, revision_file=no_evidence)
            self.assertEqual(raised.exception.code, ErrorCode.SCHEMA_INVALID.value)
            self.assertEqual((project / "project.json").read_text(encoding="utf-8"), before_state)

    def test_accepted_limitation_three_elements_and_disclosure_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            report_art = _add_artifact(project, content=b"report")
            decision = _add_decision(project)
            lim = review_limitation_add_command(
                project,
                text="样本仅覆盖单一地市，不外推全国。",
                decision_id=decision["id"],
            )["limitation"]
            f1 = _write_json(project / "drafts" / "f1.json", _findings([_issue("F-001")]))
            sub = review_submit_command(project, findings_file=f1)

            # Missing reason
            missing_reason = _write_json(
                project / "drafts" / "rev_no_reason.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "接受限制",
                            "status": "accepted_limitation",
                            "user_decision_id": decision["id"],
                            "limitation_id": lim["id"],
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError):
                review_revise_command(project, revision_file=missing_reason)

            # Missing decision
            missing_dec = _write_json(
                project / "drafts" / "rev_no_dec.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "接受限制",
                            "status": "accepted_limitation",
                            "reason": "时间窗限制",
                            "limitation_id": lim["id"],
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError):
                review_revise_command(project, revision_file=missing_dec)

            # Non-active decision
            stale_dec = _add_decision(project, status="superseded")
            bad_dec = _write_json(
                project / "drafts" / "rev_bad_dec.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "接受限制",
                            "status": "accepted_limitation",
                            "reason": "时间窗限制",
                            "user_decision_id": stale_dec["id"],
                            "limitation_id": lim["id"],
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError) as raised:
                review_revise_command(project, revision_file=bad_dec)
            self.assertEqual(raised.exception.code, ErrorCode.LIMITATION_UNDISCLOSED.value)

            # Unknown limitation
            bad_lim = _write_json(
                project / "drafts" / "rev_bad_lim.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "接受限制",
                            "status": "accepted_limitation",
                            "reason": "时间窗限制",
                            "user_decision_id": decision["id"],
                            "limitation_id": "L-999",
                        }
                    ],
                },
            )
            with self.assertRaises(MrpError) as raised:
                review_revise_command(project, revision_file=bad_lim)
            self.assertEqual(raised.exception.code, ErrorCode.LIMITATION_UNDISCLOSED.value)

            # Valid three elements -> revise & recheck pass, but undisclosed blocks release
            valid_rev = _write_json(
                project / "drafts" / "rev_ok.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "接受限制并待报告披露",
                            "status": "accepted_limitation",
                            "reason": "样本覆盖范围受限于本次调查经费与周期",
                            "user_decision_id": decision["id"],
                            "limitation_id": lim["id"],
                        }
                    ],
                },
            )
            rev = review_revise_command(project, revision_file=valid_rev)
            self.assertEqual(rev["remaining_blockers"], [])

            f2 = _write_json(project / "drafts" / "f2.json", _findings([]))
            recheck = review_recheck_command(project, findings_file=f2)
            self.assertEqual(recheck["outcome"], "passed")

            status_undisclosed = review_status_command(project)
            self.assertFalse(status_undisclosed["release_check"]["ok"])
            self.assertEqual(
                status_undisclosed["release_check"]["undisclosed_limitations"], [lim["id"]]
            )

            # Once disclosed_in points to a current report artifact, release check passes
            state = load_state(project)
            state["limitations"][0]["disclosed_in"] = [report_art["id"]]
            save_state(project, state)
            self.assertTrue(review_status_command(project)["release_check"]["ok"])

    def test_declined_blocker_cannot_clear_review_and_new_major_reopens(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            _add_artifact(project)
            f1 = _write_json(project / "drafts" / "f1.json", _findings([_issue("F-001")]))
            sub = review_submit_command(project, findings_file=f1)

            rev_declined = _write_json(
                project / "drafts" / "rev_declined.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "不同意该意见，暂不修改",
                            "status": "declined",
                            "evidence": "内部讨论记录",
                        }
                    ],
                },
            )
            rev = review_revise_command(project, revision_file=rev_declined)
            self.assertEqual(rev["declined_blockers"], ["F-001"])
            self.assertEqual(rev["remaining_blockers"], ["F-001"])

            f_empty = _write_json(project / "drafts" / "f_empty.json", _findings([]))
            rc1 = review_recheck_command(project, findings_file=f_empty)
            self.assertEqual(rc1["outcome"], "changes_required")
            self.assertEqual(rc1["unresolved_previous_blockers"][0]["issue_id"], "F-001")
            self.assertFalse(review_status_command(project)["release_check"]["ok"])

            # Recheck allows new issue id; new major triggers reopened loop
            f_new_major = _write_json(
                project / "drafts" / "f_new.json",
                _findings([_issue("F-002", severity="major", finding="表 2 分母口径不一致")]),
            )
            rc2 = review_recheck_command(project, findings_file=f_new_major)
            self.assertEqual(rc2["outcome"], "reopened")
            self.assertEqual(rc2["review"]["sequence"], 3)
            self.assertEqual(rc2["new_blockers"][0]["id"], "F-002")

            state = load_state(project)
            self.assertEqual(len(state["reviews"]), 3)
            self.assertIn("RV-003", "；".join(manifest.stale_release_reasons(state)))
            # Previous findings files remain on disk as history
            self.assertTrue((project / sub["findings_path"]).is_file())

            # Revise F-002 and recheck -> passed
            rev2 = _write_json(
                project / "drafts" / "rev2.json",
                {
                    "review_id": rc2["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-002",
                            "action": "统一表 1 与正文样本量口径",
                            "status": "completed",
                            "evidence": "已核对并修正表 1 分母",
                        }
                    ],
                },
            )
            review_revise_command(project, revision_file=rev2)
            rc3 = review_recheck_command(project, findings_file=f_empty)
            self.assertEqual(rc3["outcome"], "passed")
            self.assertEqual(rc3["review"]["sequence"], 4)
            self.assertTrue(review_status_command(project)["release_check"]["ok"])

    def test_tampered_revision_file_and_invalidated_disclosure_are_caught(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = make_project(Path(directory) / "project")
            report_art = _add_artifact(project, content=b"report")
            decision = _add_decision(project)
            lim = review_limitation_add_command(
                project,
                text="仅涵盖单一季度数据",
                decision_id=decision["id"],
            )["limitation"]
            f1 = _write_json(project / "drafts" / "f1.json", _findings([_issue("F-001")]))
            sub = review_submit_command(project, findings_file=f1)
            rev_path = _write_json(
                project / "drafts" / "rev_ok.json",
                {
                    "review_id": sub["review"]["id"],
                    "items": [
                        {
                            "issue_id": "F-001",
                            "action": "接受为限制项",
                            "status": "accepted_limitation",
                            "reason": "历史数据仅一季度",
                            "user_decision_id": decision["id"],
                            "limitation_id": lim["id"],
                        }
                    ],
                },
            )
            rev = review_revise_command(project, revision_file=rev_path)
            f2 = _write_json(project / "drafts" / "f2.json", _findings([]))
            review_recheck_command(project, findings_file=f2)

            # Disclosure pointing to an invalidated artifact does not count
            state = load_state(project)
            state["limitations"][0]["disclosed_in"] = [report_art["id"]]
            save_state(project, state)
            self.assertTrue(review_status_command(project)["release_check"]["ok"])

            state = load_state(project)
            state["artifacts"][0]["status"] = "invalidated"
            save_state(project, state)
            st = review_status_command(project)
            self.assertFalse(st["release_check"]["ok"])
            self.assertIn(lim["id"], st["release_check"]["undisclosed_limitations"])

            # Tampered revision file raises HASH_MISMATCH
            rev_disk = project / rev["revision"]["path"]
            rev_disk.write_text('{"tampered": true}\n', encoding="utf-8")
            with self.assertRaises(MrpError) as raised:
                review_status_command(project)
            self.assertEqual(raised.exception.code, ErrorCode.HASH_MISMATCH.value)


if __name__ == "__main__":
    unittest.main()
