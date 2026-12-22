"""Schema 2.0 documents used by the v2 engine (design sections 3.2 and 9.3)."""

from __future__ import annotations

import json
from functools import cache
from typing import Any

from jsonschema import Draft202012Validator

from mrp.domain.errors import ErrorCode, MrpError
from mrp.resources import read_resource_text

STATE_SCHEMA = "state-v2.schema.json"
PLAN_SCHEMAS: dict[str, str] = {
    "questionnaire": "questionnaire-plan-v2.schema.json",
    "sampling": "sampling-plan-v2.schema.json",
    "simulation": "simulation-plan-v2.schema.json",
    "quality": "quality-plan-v2.schema.json",
    "analysis": "analysis-plan-v2.schema.json",
    "forecast": "forecast-plan-v2.schema.json",
}
REVIEW_SCHEMA = "review-v2.schema.json"
REVISION_SCHEMA = "revision-v2.schema.json"
MANIFEST_SCHEMA = "manifest-v2.schema.json"
REPORT_MODEL_SCHEMA = "report-model-v2.schema.json"
REPORT_SPEC_SCHEMA = "report-spec-v2.schema.json"
LAYOUT_REPORT_SCHEMA = "layout-report-v2.schema.json"


@cache
def load_schema(name: str) -> dict[str, Any]:
    """Load and cache one schema document from the installed resource package."""

    text = read_resource_text("schemas/" + name)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.RESOURCE_INVALID,
            object="schema:" + name,
            reason="Schema 文件不是合法 JSON：" + name + "（" + str(exc) + "）",
            fix=["修正该 Schema 文件的 JSON 语法后重新运行", "重新安装 market-research-pipeline 包"],
        ) from exc


@cache
def validator_for(name: str) -> Draft202012Validator:
    """Return a cached validator for one schema document."""

    return Draft202012Validator(load_schema(name))


def validate_document(document: Any, schema_name: str) -> None:
    """Validate a document against one schema, raising a structured error."""

    validator = validator_for(schema_name)
    errors = sorted(validator.iter_errors(document), key=lambda item: list(item.path))
    if not errors:
        return
    details: list[str] = []
    for error in errors[:10]:
        location = ".".join(str(part) for part in error.path) or "<root>"
        details.append(location + ": " + error.message)
    raise MrpError(
        ErrorCode.SCHEMA_INVALID,
        object=schema_name,
        reason="文档不符合 " + schema_name + "：" + "；".join(details),
        fix=["按 Schema 修正文档后重新提交", "查看内嵌 Schema 定义：schemas/" + schema_name],
        details={"schema": schema_name, "errors": details},
    )
