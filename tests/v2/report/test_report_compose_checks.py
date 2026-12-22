from __future__ import annotations

import unittest
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.domain.hashing import canonical_sha256
from mrp.engine.report import checks, compose


def _fixture_model(
    *,
    profile: str = "academic",
    data_origin: str = "real",
    release_class: str = "evidence",
    results: list[dict[str, Any]] | None = None,
    limitations: list[dict[str, str]] | None = None,
    allowed_numbers: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema_version": "2.0",
        "meta": {
            "title": "测试报告",
            "profile": profile,
            "release_class": release_class,
            "data_origin": data_origin,
            "generated_at": "2026-12-19T12:00:00+00:00",
            "software_version": "2.0.0-dev",
        },
        "results": results
        if results is not None
        else [
            {
                "id": "AR-001:desc",
                "method": "descriptive",
                "status": "succeeded",
                "failure_reason": None,
                "values": {
                    "estimates": [{"name": "x", "value": 0.42, "se": 0.11, "p": 0.001}],
                    "diagnostics": {"r2": 0.31},
                },
                "sample": {"n": 120, "denominator": 120, "weighted": False},
            }
        ],
        "tables": [
            {
                "id": "AR-001:summary",
                "title": "核心统计汇总表",
                "columns": ["指标", "数值"],
                "rows": [["均值", 0.42], ["样本量", 120]],
                "source": "AR-001:desc",
                "note": "未加权样本统计",
            }
        ],
        "figures": [
            {
                "id": "fig-1",
                "title": "变量分布直方图",
                "caption": "展示核心指标的分布特征。",
                "x_label": "指标得分",
                "y_label": "受访者人数",
                "x_unit": "分",
                "y_unit": "人",
                "denominator": 120,
                "source": "AR-001:desc",
                "figure_number": "图 1",
            }
        ],
        "sources": {
            "inputs": [{"ref": "IN-001", "sha256": "a" * 64, "origin": data_origin if data_origin in ("real", "simulated") else "unknown"}],
            "plans": [{"ref": "PL-001", "sha256": "b" * 64}],
            "artifacts": [{"ref": "AR-001", "sha256": "c" * 64}],
            "provenance_chain": ["IN-001"],
            "release_class": release_class,
        },
        "limitations": limitations if limitations is not None else [{"ref": "L-001", "text": "便利抽样不作总体外推。"}],
        "allowed_numbers": allowed_numbers if allowed_numbers is not None else [{"value": "2026", "source": "报告年份", "reason": "研究年度"}],
    }
    body["snapshot_sha256"] = canonical_sha256(body)
    return body


class ReportComposeAndChecksTests(unittest.TestCase):
    def test_compose_expands_all_token_kinds_and_passes_checks(self) -> None:
        model = _fixture_model()
        narrative = (
            "## 研究背景\n\n"
            "本研究于 2026 年开展，有效样本量为 [[v:AR-001:desc.sample.n]]，"
            "核心估计值为 [[v:AR-001:desc.estimates.0.value]]。\n\n"
            "[[table:AR-001:summary]]\n\n"
            "[[figure:fig-1]]\n\n"
            "数据来源：[[source:input:IN-001]]，限制说明：[[limitation:L-001]]。\n"
        )
        composed = compose.compose_report(
            model,
            narrative,
            {"schema_version": "2.0", "require_sections": ["研究背景"]},
        )
        md = composed["markdown"]
        self.assertIn("120", md)
        self.assertIn("0.42", md)
        self.assertIn("核心统计汇总表", md)
        self.assertIn("变量分布直方图", md)
        self.assertIn("a" * 64, md)
        self.assertIn("L-001", md)
        self.assertEqual(
            composed["token_counts"],
            {"v": 2, "table": 1, "figure": 1, "source": 1, "limitation": 1},
        )
        check_res = compose.verify_composed_report(md, model)
        self.assertTrue(check_res["ok"])

    def test_unresolved_and_cross_track_tokens_report_line_col(self) -> None:
        model = _fixture_model()
        with self.assertRaises(MrpError) as ctx:
            compose.compose_report(model, "第一行正常。\n第二行引用 [[v:AR-999:missing.value]]。\n", {})
        self.assertEqual(ctx.exception.code, ErrorCode.REPORT_TOKEN_UNRESOLVED.value)
        self.assertEqual(ctx.exception.details["line"], 2)

        with self.assertRaises(MrpError) as ctx_kind:
            compose.compose_report(model, "错误类别 [[foo:bar]]。\n", {})
        self.assertEqual(ctx_kind.exception.code, ErrorCode.REPORT_TOKEN_UNRESOLVED.value)

        with self.assertRaises(MrpError) as ctx_unclosed:
            compose.compose_report(model, "未闭合 [[v:AR-001:desc.sample.n\n", {})
        self.assertEqual(ctx_unclosed.exception.code, ErrorCode.REPORT_TOKEN_UNRESOLVED.value)

    def test_placeholder_detection_covers_chinese_and_brackets(self) -> None:
        model = _fixture_model()
        samples = [
            "这里有一个 [TODO] 标记。",
            "结论部分待补充。",
            "请填写 <目标市场规模>。",
            "结果详见此处填写。",
            "数字为 XXX。",
        ]
        for text in samples:
            with self.subTest(text=text):
                with self.assertRaises(MrpError) as ctx:
                    compose.compose_report(model, text, {})
                self.assertEqual(ctx.exception.code, ErrorCode.REPORT_PLACEHOLDER.value)

    def test_untraceable_number_reports_candidates_and_unit_mismatch(self) -> None:
        model = _fixture_model()
        with self.assertRaises(MrpError) as ctx:
            compose.compose_report(model, "本研究发现关键系数约为 0.45。", {})
        self.assertEqual(ctx.exception.code, ErrorCode.REPORT_NUMBER_UNTRACEABLE.value)
        issues = ctx.exception.details["untraceable"]
        self.assertEqual(issues[0]["value"], "0.45")
        self.assertTrue(issues[0]["candidates"])
        self.assertEqual(issues[0]["candidates"][0]["value"], 0.42)

        with self.assertRaises(MrpError) as pct_ctx:
            compose.compose_report(model, "占比达到 42%。", {})
        self.assertEqual(pct_ctx.exception.code, ErrorCode.REPORT_NUMBER_UNTRACEABLE.value)
        self.assertTrue(pct_ctx.exception.details["untraceable"][0]["unit_mismatch"])

    def test_allowed_numbers_and_math_symbol_table(self) -> None:
        model = _fixture_model(
            allowed_numbers=[
                {"value": "2025", "source": "参考文献", "reason": "文献出版年份"},
                {"value": "5", "source": "量表设计", "reason": "5 点李克特量表上界"},
            ]
        )
        narrative = "量表采用 5 点计分（参考 2025 年文献），区间公式为 $z_{\\alpha/2} \\cdot \\sigma$。\n"
        with self.assertRaises(MrpError) as sym_ctx:
            compose.compose_report(model, narrative, {"symbols": []})
        self.assertEqual(sym_ctx.exception.code, ErrorCode.INVALID_ARGUMENT.value)
        self.assertIn("z_{\\alpha/2}", sym_ctx.exception.details["missing_symbols"])

        ok = compose.compose_report(
            model,
            narrative,
            {
                "symbols": [
                    {"symbol": "z_{\\alpha/2}", "definition": "标准正态双侧分位数", "unit": "无量纲"},
                    {"symbol": "\\sigma", "definition": "标准误", "unit": "分"},
                ]
            },
        )
        self.assertIn("公式符号定义表", ok["markdown"])

    def test_weighted_claim_on_unweighted_results_is_rejected(self) -> None:
        model = _fixture_model()
        with self.assertRaises(MrpError) as ctx:
            compose.compose_report(model, "本研究报告了加权估计结果。", {})
        self.assertEqual(ctx.exception.code, ErrorCode.INVALID_ARGUMENT.value)

        ok = compose.compose_report(model, "本研究报告了未加权样本统计结果。", {})
        self.assertIn("未加权", ok["markdown"])

    def test_simulated_and_partial_disclosures_are_enforced(self) -> None:
        model = _fixture_model(
            profile="professional",
            data_origin="simulated",
            release_class="rehearsal",
            results=[
                {
                    "id": "AR-001:desc",
                    "method": "descriptive",
                    "status": "succeeded",
                    "failure_reason": None,
                    "values": {"estimates": [{"name": "x", "value": 0.42}]},
                    "sample": {"n": 120, "denominator": 120, "weighted": False},
                },
                {
                    "id": "AR-001:reg",
                    "method": "linear_regression",
                    "status": "failed",
                    "failure_reason": "自变量完全共线性",
                    "values": {},
                    "sample": {"n": 0, "denominator": 0, "weighted": False},
                },
            ],
        )
        composed = compose.compose_report(model, "[[table:AR-001:summary]]\n核心结果已完成演练。", {})
        md = composed["markdown"]
        self.assertIn("模拟演练声明", md)
        self.assertIn("AR-001:reg", md)
        self.assertIn("自变量完全共线性", md)

        # Stripping the failure disclosure fails check with exit 5.
        tampered = md.replace("自变量完全共线性", "已省略")
        with self.assertRaises(MrpError) as ctx:
            compose.verify_composed_report(tampered, model, exit_code=ExitCode.ACCEPTANCE_FAILED)
        self.assertEqual(ctx.exception.exit_code, ExitCode.ACCEPTANCE_FAILED)

        # Stripping a source hash fails sources check.
        tampered_src = md.replace("a" * 64, "missing-hash")
        with self.assertRaises(MrpError) as src_ctx:
            checks.check_sources_complete(tampered_src, model, exit_code=ExitCode.ACCEPTANCE_FAILED)
        self.assertEqual(src_ctx.exception.exit_code, ExitCode.ACCEPTANCE_FAILED)

    def test_professional_template_and_empty_section_check(self) -> None:
        model = _fixture_model(profile="professional")
        with self.assertRaises(MrpError) as ctx:
            compose.compose_report(
                model,
                "## 执行摘要\n\n## 后续章节\n内容。\n",
                {"require_sections": ["执行摘要"]},
            )
        self.assertEqual(ctx.exception.code, ErrorCode.REPORT_PLACEHOLDER.value)


if __name__ == "__main__":
    unittest.main()
