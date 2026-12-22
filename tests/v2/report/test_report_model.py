from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.report import model as report_model
from mrp.engine.state import load_state
from tests.v2.execution.fixtures import (
    analysis_plan,
    submit_and_confirm,
    tracked_project,
    write_json,
)


def _sample_analysis_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [2.1, 3.9, 6.2, 8.1, 9.8, 12.1, 14.0, 16.2],
        }
    )


def _sample_forecast_frame() -> pd.DataFrame:
    dates = pd.date_range("2023-01-01", periods=24, freq="MS")
    values = [100 + i * 2.5 + (i % 3) for i in range(24)]
    return pd.DataFrame({"month": dates.strftime("%Y-%m-%d"), "sales": values})


class ReportModelTests(unittest.TestCase):
    def test_build_model_from_analysis_and_limitations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _sample_analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
            lim = commands.review_limitation_add_command(
                project,
                text="样本仅覆盖单批测试记录，不作外部总体推断。",
            )
            state = load_state(project)
            spec = {
                "schema_version": "2.0",
                "title": "香料市场调研分析报告",
                "profile": "academic",
                "figures": [
                    {
                        "id": "fig-xy",
                        "title": "自变量与响应值散点图",
                        "caption": "展示两个核心测量变量之间的正向线性关系。",
                        "x_label": "自变量得分",
                        "y_label": "响应值",
                        "x_unit": "分",
                        "y_unit": "分",
                        "denominator": 8,
                        "source": analyzed["artifact"]["id"],
                        "figure_number": "图 1",
                    }
                ],
                "allowed_numbers": [
                    {"value": "2026", "source": "项目元数据", "reason": "报告生成年份"}
                ],
            }
            built, selected = report_model.build_report_model(project, state, spec)
            self.assertEqual([a["id"] for a in selected], [analyzed["artifact"]["id"]])
            self.assertEqual(built["meta"]["data_origin"], "real")
            self.assertEqual(built["meta"]["release_class"], "evidence")
            self.assertEqual(built["limitations"], [{"ref": lim["limitation"]["id"], "text": lim["limitation"]["text"]}])
            self.assertEqual(built["sources"]["artifacts"][0]["ref"], analyzed["artifact"]["id"])
            self.assertEqual(built["sources"]["inputs"][0]["ref"], dataset["id"])
            self.assertTrue(built["sources"]["plans"])
            self.assertEqual(len(built["results"]), 2)
            self.assertTrue(built["tables"])
            self.assertEqual(len(built["snapshot_sha256"]), 64)

    def test_partial_analysis_result_is_included_with_failure_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _sample_analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(
                    dataset["path"],
                    methods=[
                        {
                            "id": "describe",
                            "type": "descriptive",
                            "rationale": "基础描述",
                            "variables": ["x", "y"],
                        },
                        {
                            "id": "broken_corr",
                            "type": "correlation",
                            "rationale": "缺失列触发失败",
                            "x": "x",
                            "y": "missing_col",
                        },
                    ],
                ),
                decision_id=gates["method"],
            )
            with self.assertRaises(MrpError) as ctx:
                commands.analyze_command(project, plan_id=plan["plan"]["id"])
            self.assertEqual(ctx.exception.code, ErrorCode.EXECUTION_PARTIAL.value)

            state = load_state(project)
            built, _ = report_model.build_report_model(
                project,
                state,
                {"schema_version": "2.0", "profile": "professional"},
            )
            by_method = {item["id"].split(":", 1)[1]: item for item in built["results"]}
            self.assertEqual(by_method["describe"]["status"], "succeeded")
            self.assertEqual(by_method["broken_corr"]["status"], "failed")
            self.assertTrue(by_method["broken_corr"]["failure_reason"])

    def test_all_failed_result_is_rejected_by_result_binding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _sample_analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(
                    dataset["path"],
                    methods=[
                        {
                            "id": "bad",
                            "type": "correlation",
                            "rationale": "故意失败",
                            "x": "x",
                            "y": "nonexistent",
                        }
                    ],
                ),
                decision_id=gates["method"],
            )
            with self.assertRaises(MrpError) as ctx:
                commands.analyze_command(project, plan_id=plan["plan"]["id"])
            self.assertEqual(ctx.exception.code, ErrorCode.ALL_METHODS_FAILED.value)
            failed_id = ctx.exception.details["artifact_id"]

            state = load_state(project)
            with self.assertRaises(MrpError) as auto_ctx:
                report_model.build_report_model(project, state, {"schema_version": "2.0"})
            self.assertEqual(auto_ctx.exception.code, ErrorCode.PROVENANCE_TRACK_CONFLICT.value)

            with self.assertRaises(MrpError) as explicit_ctx:
                report_model.build_report_model(
                    project,
                    state,
                    {"schema_version": "2.0", "result_artifact_ids": [failed_id]},
                )
            self.assertEqual(explicit_ctx.exception.code, ErrorCode.PROVENANCE_TRACK_CONFLICT.value)

    def test_tampered_result_file_triggers_hash_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _sample_analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
            result_path = project / analyzed["result_path"]
            result_path.write_text(result_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
            state = load_state(project)
            with self.assertRaises(MrpError) as ctx:
                report_model.build_report_model(project, state, {"schema_version": "2.0"})
            self.assertEqual(ctx.exception.code, ErrorCode.HASH_MISMATCH.value)

    def test_invalidated_and_cross_track_results_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _sample_analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
            aid = analyzed["artifact"]["id"]

            # Cross-track conflict: force release_class to rehearsal while result is real.
            state = load_state(project)
            state["release"]["release_class"] = "rehearsal"
            with self.assertRaises(MrpError) as cross_ctx:
                report_model.build_report_model(
                    project,
                    state,
                    {"schema_version": "2.0", "result_artifact_ids": [aid]},
                )
            self.assertEqual(cross_ctx.exception.code, ErrorCode.PROVENANCE_TRACK_CONFLICT.value)

            # Invalidated artifact conflict.
            stale_state = load_state(project)
            for item in stale_state["artifacts"]:
                if item["id"] == aid:
                    item["status"] = "invalidated"
            with self.assertRaises(MrpError) as inv_ctx:
                report_model.build_report_model(
                    project,
                    stale_state,
                    {"schema_version": "2.0", "result_artifact_ids": [aid]},
                )
            self.assertEqual(inv_ctx.exception.code, ErrorCode.PROVENANCE_TRACK_CONFLICT.value)

    def test_bare_internal_and_default_labels_are_rejected(self) -> None:
        tables = [
            {
                "id": "t1",
                "title": "Forecast: sales",
                "columns": ["指标", "数值"],
                "rows": [],
                "source": "AR-001",
            }
        ]
        with self.assertRaises(MrpError) as ctx:
            report_model.validate_descriptor_labels(tables, [])
        self.assertEqual(ctx.exception.code, ErrorCode.INVALID_ARGUMENT.value)

        bad_fig = [
            {
                "id": "f1",
                "title": " perceived_value ",
                "caption": "描述图注",
                "x_label": "样本组",
                "y_label": "Count",
                "x_unit": "组",
                "y_unit": "个",
                "denominator": 10,
                "source": "AR-001",
            }
        ]
        with self.assertRaises(MrpError) as ctx2:
            report_model.validate_descriptor_labels([], bad_fig)
        self.assertEqual(ctx2.exception.code, ErrorCode.INVALID_ARGUMENT.value)

        good_fig = [
            {
                "id": "f2",
                "title": "感知价值分布图",
                "caption": "受访者感知价值评分分布。",
                "x_label": "感知价值",
                "y_label": "Count",
                "x_unit": "分",
                "y_unit": "人",
                "denominator": 10,
                "source": "AR-001",
            }
        ]
        with self.assertRaises(MrpError) as ctx3:
            report_model.validate_descriptor_labels([], good_fig)
        self.assertEqual(ctx3.exception.code, ErrorCode.INVALID_ARGUMENT.value)

    def test_spec_schema_rejects_unknown_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = write_json(
                Path(tmp) / "bad-spec.json",
                {"schema_version": "2.0", "bogus": True},
            )
            with self.assertRaises(MrpError) as ctx:
                report_model.load_report_spec(bad)
            self.assertEqual(ctx.exception.code, ErrorCode.SCHEMA_INVALID.value)

    def test_simulated_report_sets_rehearsal_release_class(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(Path(tmp), _sample_analysis_frame())
            plan = submit_and_confirm(
                project,
                plan_type="analysis",
                document=analysis_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            analyzed = commands.analyze_command(project, plan_id=plan["plan"]["id"])
            state = load_state(project)
            state["release"]["release_class"] = "rehearsal"
            for item in state["inputs"]:
                item["origin"] = "simulated"
            for item in state["artifacts"]:
                if item["id"] == analyzed["artifact"]["id"]:
                    item["provenance"]["origin"] = "simulated"
                    item["provenance"]["track"] = "simulated"
            built, _ = report_model.build_report_model(project, state, {"schema_version": "2.0"})
            self.assertEqual(built["meta"]["data_origin"], "simulated")
            self.assertEqual(built["meta"]["release_class"], "rehearsal")

    def test_forecast_model_produces_comparison_and_forecast_tables(self) -> None:
        from tests.v2.execution.fixtures import forecast_plan

        with tempfile.TemporaryDirectory() as tmp:
            project, dataset, gates = tracked_project(
                Path(tmp),
                _sample_forecast_frame(),
                filename="sales.csv",
            )
            plan = submit_and_confirm(
                project,
                plan_type="forecast",
                document=forecast_plan(dataset["path"]),
                decision_id=gates["method"],
            )
            fc = commands.forecast_command(project, plan_id=plan["plan"]["id"])
            state = load_state(project)
            built, _ = report_model.build_report_model(
                project,
                state,
                {"schema_version": "2.0", "profile": "academic"},
            )
            table_ids = {t["id"] for t in built["tables"]}
            aid = fc["artifact"]["id"]
            self.assertIn(f"{aid}:comparison", table_ids)
            self.assertIn(f"{aid}:forecast", table_ids)
            # Confirm report_model file JSON is strict and round-trips cleanly.
            encoded = json.dumps(built, ensure_ascii=False, allow_nan=False)
            self.assertIn(aid, encoded)


if __name__ == "__main__":
    unittest.main()
