"""Security regressions for derive expressions, CSV exports and data profiles."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.commands.data import (
    _apply_operation,
    _csv_bytes,
    _data_dictionary,
    _data_profile,
)
from mrp.engine.state import load_state
from tests.v2.engine_helpers import make_project
from tests.v2.execution import fixtures as execution_fixtures
from tests.v2.helpers import parse_stdout, run_cli


def _derive_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "usage_score": [1.0, 2.0, 3.0, np.nan],
            "value_score": [5.0, 4.0, 3.0, 2.0],
            "enterprise_size": ["micro", "small", "micro", "small"],
            "flag": [True, False, True, False],
            "odd name": [10, 20, 30, 40],
            "a-b": [1, 2, 3, 4],
            "中文列": [1.0, 2.5, 3.0, 4.5],
            "note": ["ok", "a`b", "x", "y"],
        }
    )


def _derive(frame: pd.DataFrame, expression: object) -> tuple[pd.DataFrame, dict[str, object]]:
    return _apply_operation(
        frame.copy(deep=True),
        {"type": "derive", "new_column": "derived", "expression": expression},
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("usage_score * 2", [2.0, 4.0, 6.0, np.nan]),
        ("usage_score + value_score", [6.0, 6.0, 6.0, np.nan]),
        ("(usage_score + value_score) / 2", [3.0, 3.0, 3.0, np.nan]),
        ("value_score ** 2", [25.0, 16.0, 9.0, 4.0]),
        ("usage_score % 2", [1.0, 0.0, 1.0, np.nan]),
        ("usage_score // 2", [0.0, 1.0, 1.0, np.nan]),
        ("-usage_score + 10", [9.0, 8.0, 7.0, np.nan]),
        ("usage_score >= 2", [False, True, True, False]),
        ("enterprise_size == 'small'", [False, True, False, True]),
        ('enterprise_size != "micro"', [False, True, False, True]),
        ("(usage_score > 1) & (value_score >= 3)", [False, True, True, False]),
        ("usage_score > 1 and value_score >= 3", [False, True, True, False]),
        ("not flag", [False, True, False, True]),
        ("~flag", [False, True, False, True]),
        ("flag == True", [True, False, True, False]),
        ("value_score == 5.0", [True, False, False, False]),
        ("`odd name` * 2", [20, 40, 60, 80]),
        ("`a-b` + `odd name`", [11, 22, 33, 44]),
        ("中文列 * 2", [2.0, 5.0, 6.0, 9.0]),
        ("note == 'a`b'", [False, True, False, False]),
        ("7", [7, 7, 7, 7]),
        ("True", [True, True, True, True]),
        ("not True", [False, False, False, False]),
        ("~False", [True, True, True, True]),
        (
            "enterprise_size == \"__import__('os').system('echo pwned')\"",
            [False, False, False, False],
        ),
    ],
)
def test_legitimate_derive_expressions_keep_v2_behavior(
    expression: str, expected: list[object]
) -> None:
    result, log = _derive(_derive_frame(), expression)
    expected_series = pd.Series(expected, name="derived")
    pd.testing.assert_series_equal(result["derived"], expected_series)
    assert log["type"] == "derive"
    assert log["affected"] == int(expected_series.notna().sum())
    assert log["rows_before"] == log["rows_after"] == 4


@pytest.mark.parametrize(
    ("expression", "fragment"),
    [
        ("__import__('os').system('echo pwned')", "函数调用"),
        ("open('marker.txt', 'w').write('pwned')", "函数调用"),
        ("eval('usage_score * 2')", "函数调用"),
        ("exec('usage_score = 0')", "函数调用"),
        ("globals()", "函数调用"),
        ("abs(usage_score)", "函数调用"),
        ("usage_score.__class__", "属性访问"),
        ("usage_score.__class__.__mro__", "属性访问"),
        ("usage_score[0]", "下标"),
        ("usage_score.loc[0]", "下标"),
        ("usage_score @ usage_score", "不支持的运算符"),
        ("usage_score << 1", "不支持的运算符"),
        ("usage_score ** 100", "指数"),
        ("2 ** 1000000", "指数"),
        ("usage_score ** usage_score", "指数"),
        ("value_score ** (1 + 1)", "指数"),
        ("'a' * 100000000", "数值"),
        ("enterprise_size + 'suffix'", "数值"),
        ("usage_score and value_score", "布尔"),
        ("usage_score > 0 if flag else False", "不支持的表达式语法"),
        ("lambda: 1", "不支持的表达式语法"),
        ("[x for x in usage_score]", "不支持的表达式语法"),
        ("[usage_score]", "不支持的表达式语法"),
        ("f'{usage_score}'", "不支持的表达式语法"),
        ("(usage_score := 1)", "不支持的表达式语法"),
        ("usage_score; __import__('os')", "语法无效"),
        ("usage_score > 1 > value_score", "链式比较"),
        ("1e400 + usage_score", "有限数"),
        ("1" * 50 + " + usage_score", "整数"),
        ("missing_column + 1", "不存在的列"),
        ("`missing column` * 2", "不存在的列"),
        ("`usage_score) + __import__('os').system('echo pwned') + (`", "不存在的列"),
        ("`unterminated", "反引号"),
        ("`   ` * 2", "不存在的列"),
        ("usage_score + " + " + ".join(["1"] * 300), "复杂"),
        ("(" * 500 + "usage_score" + ")" * 500, "语法无效"),
        (" " * 5000 + "usage_score", "过长"),
        ("", "不能为空"),
        ("   ", "不能为空"),
    ],
)
def test_malicious_or_unbounded_derive_expressions_are_rejected(
    expression: str, fragment: str
) -> None:
    frame = _derive_frame()
    snapshot = frame.copy(deep=True)
    with pytest.raises(MrpError) as raised:
        _derive(frame, expression)
    error = raised.value
    assert error.code == ErrorCode.INVALID_ARGUMENT.value
    assert error.exit_code == 2
    assert error.object == "quality plan operations derive"
    assert "无法派生列 derived" in error.reason
    assert fragment in error.reason
    assert error.fix
    pd.testing.assert_frame_equal(frame, snapshot)


def test_non_string_derive_expression_is_rejected_with_mrp_error() -> None:
    with pytest.raises(MrpError) as raised:
        _derive(_derive_frame(), 123)
    assert raised.value.code == ErrorCode.INVALID_ARGUMENT.value
    assert "必须是字符串" in raised.value.reason


def test_quality_command_refuses_code_injection_without_side_effects(tmp_path: Path) -> None:
    frame = pd.DataFrame({"score": [1.0, 2.0, 3.0], "group": ["a", "b", "a"]})
    project, entry, gates = execution_fixtures.tracked_project(tmp_path, frame)
    marker = tmp_path / "pwned.txt"
    payload = (
        "__import__('pathlib').Path("
        + repr(marker.as_posix())
        + ").write_text('pwned')"
    )
    plan = {
        "schema_version": "2.0",
        "status": "confirmed",
        "input": entry["path"],
        "operations": [
            {"type": "derive", "new_column": "leak", "expression": payload},
        ],
        "output": "inputs/IN-002/cleaned.csv",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }
    submitted = execution_fixtures.submit_and_confirm(
        project, plan_type="quality", document=plan, decision_id=gates["data"]
    )
    state_before = (project / "project.json").read_bytes()
    with pytest.raises(MrpError) as raised:
        commands.quality_command(project, plan_id=submitted["plan"]["id"])
    assert raised.value.code == ErrorCode.INVALID_ARGUMENT.value
    assert "函数调用" in raised.value.reason
    assert not marker.exists()
    assert (project / "project.json").read_bytes() == state_before
    assert not (project / "inputs" / "IN-002" / "cleaned.csv").exists()


def _csv_rows(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode("utf-8"))))


def test_csv_export_neutralizes_formula_strings_without_touching_other_values() -> None:
    risky = [
        '=HYPERLINK("http://evil.example","click")',
        "+SUM(A1:A2)",
        "-2+3",
        "@SUM(1,1)",
        "\t=1+1",
        "\r=1+1",
        "  =1+1",
        "\u00a0=1+1",
    ]
    safe = ["'already text", "normal value", "a=b", "中=1"]
    frame = pd.DataFrame({"comment": [*risky, *safe]})
    snapshot = frame.copy(deep=True)
    rows = _csv_rows(_csv_bytes(frame))
    assert rows[0] == ["comment"]
    exported = [row[0] for row in rows[1:]]
    assert exported == ["'" + value for value in risky] + safe
    pd.testing.assert_frame_equal(frame, snapshot)


def test_csv_export_preserves_numeric_fidelity_and_mixed_cell_types() -> None:
    numeric = pd.DataFrame(
        {
            "negative_int": [-1250, 0, 7],
            "negative_float": [-2.5, 0.0, 1.25],
            "flag": [True, False, True],
            "missing": [None, 1.0, 2.0],
        }
    )
    numeric_bytes = _csv_bytes(numeric)
    rows = _csv_rows(numeric_bytes)
    assert rows[1][:2] == ["-1250", "-2.5"]
    assert rows[3][:2] == ["7", "1.25"]
    assert b"'" not in numeric_bytes
    reread = pd.read_csv(io.BytesIO(numeric_bytes))
    assert reread["negative_int"].tolist() == [-1250, 0, 7]
    assert pd.api.types.is_integer_dtype(reread["negative_int"].dtype)
    assert reread["negative_float"].tolist() == [-2.5, 0.0, 1.25]
    assert reread["flag"].tolist() == [True, False, True]
    assert reread["missing"].isna().tolist() == [True, False, False]

    mixed = pd.DataFrame(
        {"mixed": [-7, "=1+1", 3.5, "+cmd", "-5", 0.0, "safe"]}
    )
    mixed_rows = _csv_rows(_csv_bytes(mixed))
    assert [row[0] for row in mixed_rows[1:]] == [
        "-7",
        "'=1+1",
        "3.5",
        "'+cmd",
        "'-5",
        "0.0",
        "safe",
    ]


def test_data_dictionary_neutralizes_formula_column_names() -> None:
    profile = {
        "columns": [
            {
                "name": "=cmd|' /C calc'!A0",
                "dtype": "str",
                "kind": "text_or_identifier",
                "missing_count": 0,
                "missing_rate": 0.0,
                "unique_count": 1,
            },
            {
                "name": "+normal_column",
                "dtype": "int64",
                "kind": "numeric_continuous",
                "missing_count": 0,
                "missing_rate": 0.0,
                "unique_count": 1,
            },
            {
                "name": "plain_column",
                "dtype": "int64",
                "kind": "numeric_continuous",
                "missing_count": 0,
                "missing_rate": 0.0,
                "unique_count": 1,
            },
        ]
    }
    rows = _csv_rows(_data_dictionary(profile))
    assert [row[0] for row in rows[1:]] == [
        "'=cmd|' /C calc'!A0",
        "'+normal_column",
        "plain_column",
    ]
    assert rows[1][3:] == ["0", "0.0", "1"]


def test_quality_export_is_formula_safe_and_keeps_raw_input_and_numeric_profile(
    tmp_path: Path,
) -> None:
    frame = pd.DataFrame(
        {
            "id": [1, 2, 3],
            "score": [-2.5, 4.0, 3.5],
            "comment": ["=1+1", "normal", "  @SUM(1,2)"],
            "contact": ["alice@example.test", "bob@example.test", "carol@example.test"],
        }
    )
    project, entry, gates = execution_fixtures.tracked_project(tmp_path, frame)
    plan = {
        "schema_version": "2.0",
        "status": "confirmed",
        "input": entry["path"],
        "operations": [
            {"type": "drop_duplicates", "columns": ["id"]},
            {"type": "derive", "new_column": "double_id", "expression": "id * 2"},
        ],
        "output": "inputs/IN-002/cleaned.csv",
        "confirmed_at": "2026-12-19T00:00:00Z",
    }
    submitted = execution_fixtures.submit_and_confirm(
        project, plan_type="quality", document=plan, decision_id=gates["data"]
    )
    result = commands.quality_command(project, plan_id=submitted["plan"]["id"])
    output = project / result["output_path"]
    rows = _csv_rows(output.read_bytes())
    header = rows[0]
    assert header == ["id", "score", "comment", "contact", "double_id"]
    assert [row[2] for row in rows[1:]] == ["'=1+1", "normal", "'  @SUM(1,2)"]
    assert [row[1] for row in rows[1:]] == ["-2.5", "4.0", "3.5"]
    assert [row[4] for row in rows[1:]] == ["2", "4", "6"]

    reread = pd.read_csv(output)
    assert reread["id"].tolist() == [1, 2, 3]
    assert reread["double_id"].tolist() == [2, 4, 6]
    assert reread["score"].tolist() == [-2.5, 4.0, 3.5]
    assert reread["comment"].tolist() == ["'=1+1", "normal", "'  @SUM(1,2)"]

    # The registered input stays byte-for-byte raw evidence for internal analysis.
    assert "=1+1,alice@example.test" in (project / entry["path"]).read_text(
        encoding="utf-8"
    )
    state = load_state(project)
    derived_profile_entry = next(
        item for item in reversed(state["artifacts"]) if item["kind"] == "data_profile"
    )
    profile_text = (project / derived_profile_entry["path"]).read_text(encoding="utf-8")
    profile = json.loads(profile_text)
    assert "sample_values" not in profile_text
    for secret in ("alice@example.test", "bob@example.test", "carol@example.test", "=1+1"):
        assert secret not in profile_text
        assert secret not in json.dumps(result, ensure_ascii=False)
    scores = {item["name"]: item for item in profile["columns"]}["score"]
    assert scores["numeric_summary"]["mean"] == pytest.approx(float(frame["score"].mean()))


def _pii_frame() -> tuple[pd.DataFrame, list[str]]:
    secrets = [
        "Alice Zhang",
        "Bob Li",
        "Carol Wu",
        "Dan Zhou",
        "Eve Sun",
        "Frank Xu",
        "alice.zhang@example.test",
        "bob.li@example.test",
        "carol.wu@example.test",
        "dan.zhou@example.test",
        "eve.sun@example.test",
        "frank.xu@example.test",
        "+86-13800138000",
        "+86-13900139000",
        "+86-13700137000",
        "+86-13600136000",
        "+86-13500135000",
        "+86-13400134000",
    ]
    frame = pd.DataFrame(
        {
            "respondent_name": secrets[0:6],
            "email": secrets[6:12],
            "phone_text": secrets[12:18],
            "score": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            "segment": ["north", "north", "south", "south", "east", "east"],
        }
    )
    return frame, secrets


def test_default_profile_withholds_raw_values_but_keeps_schema_and_statistics() -> None:
    frame, secrets = _pii_frame()
    snapshot = frame.copy(deep=True)
    profile = _data_profile(frame, "memory.csv")
    serialized = json.dumps(profile, ensure_ascii=False)
    for secret in secrets:
        assert secret not in serialized
    assert profile["value_previews_included"] is False
    assert profile["value_preview_policy"] == "withheld_by_default"
    assert profile["row_count"] == 6
    assert profile["column_count"] == 5
    assert profile["duplicate_row_count"] == 0
    columns = {item["name"]: item for item in profile["columns"]}
    for column in columns.values():
        assert "sample_values" not in column
        assert column["missing_count"] == 0
        assert column["missing_rate"] == 0.0
    assert columns["score"]["numeric_summary"]["mean"] == 3.5
    assert columns["score"]["numeric_summary"]["min"] == 1.0
    assert columns["score"]["numeric_summary"]["max"] == 6.0
    assert columns["email"]["unique_count"] == 6
    assert columns["email"]["dtype"] == "str"
    assert columns["score"]["kind"] == "numeric_continuous"
    assert columns["segment"]["kind"] == "categorical"
    assert columns["segment"]["unique_count"] == 3
    pd.testing.assert_frame_equal(frame, snapshot)


def test_explicit_opt_in_exposes_first_five_non_null_previews_only() -> None:
    frame, secrets = _pii_frame()
    frame.loc[0, "respondent_name"] = None
    profile = _data_profile(
        frame, "memory.csv", include_value_previews=True
    )
    assert profile["value_previews_included"] is True
    assert profile["value_preview_policy"] == "included_by_explicit_opt_in"
    columns = {item["name"]: item for item in profile["columns"]}
    assert columns["respondent_name"]["sample_values"] == secrets[1:6]
    assert columns["email"]["sample_values"] == secrets[6:11]
    assert columns["phone_text"]["sample_values"] == secrets[12:17]
    assert columns["score"]["sample_values"] == [1.0, 2.0, 3.0, 4.0, 5.0]
    default_profile = _data_profile(frame, "memory.csv")
    assert "sample_values" not in json.dumps(default_profile, ensure_ascii=False)


def test_cli_inspect_default_omits_raw_values_from_stdout_and_artifacts(tmp_path: Path) -> None:
    frame, secrets = _pii_frame()
    source = tmp_path / "respondents.csv"
    frame.to_csv(source, index=False)
    project = tmp_path / "cli-project"
    created = run_cli("init", "--dir", str(project), "--title", "隐私默认回归")
    assert created.returncode == 0, created.stdout + created.stderr
    completed = run_cli(
        "inspect",
        "--dir",
        str(project),
        "--input",
        str(source),
        "--origin",
        "real",
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    envelope = parse_stdout(completed)
    result = envelope["result"]
    profile_text = (project / result["profile_path"]).read_text(encoding="utf-8")
    dictionary_text = (project / result["dictionary_path"]).read_text(encoding="utf-8")
    combined_output = completed.stdout + completed.stderr
    for secret in secrets:
        assert secret not in combined_output
        assert secret not in profile_text
        assert secret not in dictionary_text
    assert "sample_values" not in profile_text
    assert "sample_values" not in json.dumps(envelope, ensure_ascii=False)
    profile = json.loads(profile_text)
    assert profile["value_previews_included"] is False
    assert profile["value_preview_policy"] == "withheld_by_default"
    assert profile["row_count"] == 6
    assert "respondent_name" in dictionary_text


def test_cli_inspect_opt_in_requires_the_explicit_flag(tmp_path: Path) -> None:
    frame, secrets = _pii_frame()
    source = tmp_path / "respondents.csv"
    frame.to_csv(source, index=False)
    project = tmp_path / "cli-preview-project"
    created = run_cli("init", "--dir", str(project), "--title", "显式预览回归")
    assert created.returncode == 0, created.stdout + created.stderr
    completed = run_cli(
        "inspect",
        "--dir",
        str(project),
        "--input",
        str(source),
        "--origin",
        "real",
        "--include-value-previews",
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    envelope = parse_stdout(completed)
    result = envelope["result"]
    assert result["profile"]["value_previews_included"] is True
    assert any("显式选择" in warning for warning in result.get("warnings", []))
    assert any(secret in completed.stdout for secret in secrets)
    assert "--include-value-previews" in run_cli("quality", "--help").stdout


def test_inspect_opt_in_is_deliberate_and_exposes_previews_with_warning(tmp_path: Path) -> None:
    frame, secrets = _pii_frame()
    source = tmp_path / "respondents.csv"
    frame.to_csv(source, index=False)
    project = make_project(tmp_path / "project", title="显式预览")
    result = commands.inspect_command(
        project,
        input_path=source,
        origin="real",
        include_value_previews=True,
    )
    assert result["profile"]["value_previews_included"] is True
    assert result["profile"]["value_preview_policy"] == "included_by_explicit_opt_in"
    assert any("显式选择" in warning for warning in result["warnings"])
    assert any(secret in json.dumps(result, ensure_ascii=False) for secret in secrets)
    persisted = json.loads((project / result["profile_path"]).read_text(encoding="utf-8"))
    columns = {item["name"]: item for item in persisted["columns"]}
    assert columns["email"]["sample_values"] == secrets[6:11]
    assert persisted["value_previews_included"] is True


def test_quality_opt_in_exposes_previews_only_when_requested(tmp_path: Path) -> None:
    frame = pd.DataFrame({"id": [1, 2], "email": ["a@example.test", "b@example.test"]})
    project, entry, gates = execution_fixtures.tracked_project(tmp_path, frame)
    for index, output in enumerate(
        ("inputs/IN-002/cleaned-default.csv", "inputs/IN-003/cleaned-preview.csv"),
        start=1,
    ):
        plan = {
            "schema_version": "2.0",
            "status": "confirmed",
            "input": entry["path"],
            "operations": [{"type": "drop_duplicates", "columns": ["id"]}],
            "output": output,
            "confirmed_at": "2026-12-19T00:00:00Z",
        }
        submitted = execution_fixtures.submit_and_confirm(
            project,
            plan_type="quality",
            document=plan,
            decision_id=gates["data"],
            name=f"quality-{index}.json",
        )
        result = commands.quality_command(
            project,
            plan_id=submitted["plan"]["id"],
            include_value_previews=index == 2,
        )
        state = load_state(project)
        profile_entry = next(
            item for item in reversed(state["artifacts"]) if item["kind"] == "data_profile"
        )
        profile_text = (project / profile_entry["path"]).read_text(encoding="utf-8")
        profile = json.loads(profile_text)
        columns = {item["name"]: item for item in profile["columns"]}
        assert "a@example.test" not in json.dumps(result, ensure_ascii=False)
        if index == 1:
            assert profile["value_previews_included"] is False
            assert "sample_values" not in profile_text
            assert "a@example.test" not in profile_text
        else:
            assert profile["value_previews_included"] is True
            assert columns["email"]["sample_values"] == [
                "a@example.test",
                "b@example.test",
            ]
