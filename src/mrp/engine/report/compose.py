"""Deterministic report composition and token resolution (Step 8, design section 7.1-7.4).

Combines a validated ``report_model`` with an agent-written ``narrative.md``
and a profile template (``academic`` or ``professional``). Every runtime block
is wrapped in ``<!-- mrp:auto:start -->`` ... ``<!-- mrp:auto:end -->`` so
acceptance checks scan agent prose without flagging engine-generated values.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.engine.report import checks
from mrp.resources import read_resource_text

__all__ = [
    "compose_report",
    "load_template",
    "resolve_narrative_tokens",
    "verify_composed_report",
]

_TOKEN_RE = re.compile(r"\[\[([^\[\]\n]+)\]\]")
_VALID_SOURCE_KINDS = frozenset({"input", "plan", "artifact", "provenance"})


def load_template(profile: str) -> str:
    """Load the Markdown report template for ``academic`` or ``professional``."""

    if profile not in ("academic", "professional"):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="profile",
            reason=f"未知的报告模板类型：{profile}",
            fix=["将 profile 设为 academic 或 professional"],
        )
    return read_resource_text(f"templates/{profile}.md")


def _line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_nl = text.rfind("\n", 0, offset)
    return line, offset - last_nl


def _blank_preserving_newlines(text: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in text)


def _format_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return "—"
        if abs(value - round(value)) <= 1e-12:
            return str(int(round(value)))
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def _token_error(
    narrative: str,
    offset: int,
    token: str,
    reason: str,
    fix: Sequence[str],
    *,
    exit_code: ExitCode | None = None,
) -> MrpError:
    line, col = _line_col(narrative, offset)
    return MrpError(
        ErrorCode.REPORT_TOKEN_UNRESOLVED,
        object=f"narrative:{line}:{col}",
        reason=f"无法解析 token “{token}”：{reason}",
        fix=list(fix),
        details={"token": token, "line": line, "column": col},
        exit_code=exit_code,
    )


def _lookup_path(root: Any, path_parts: Sequence[str]) -> tuple[bool, Any]:
    current = root
    for part in path_parts:
        if isinstance(current, Mapping):
            if part not in current:
                return False, None
            current = current[part]
        elif isinstance(current, list):
            if part.isdigit():
                index = int(part)
                if 0 <= index < len(current):
                    current = current[index]
                    continue
                return False, None
            matched = next(
                (
                    item
                    for item in current
                    if isinstance(item, Mapping)
                    and str(item.get("name") or item.get("id") or item.get("method_id") or "") == part
                ),
                None,
            )
            if matched is None:
                return False, None
            current = matched
        else:
            return False, None
    return True, current


def _resolve_value_token(
    body: str,
    report_model: Mapping[str, Any],
    *,
    narrative: str,
    offset: int,
    token: str,
    exit_code: ExitCode | None = None,
) -> str:
    results = list(report_model.get("results") or [])
    by_id = {str(item["id"]): item for item in results}

    # Allow result ids that contain ":" (e.g. "AR-001:describe.estimates.0.value").
    matched_result: Mapping[str, Any] | None = None
    remainder = ""
    for rid in sorted(by_id, key=len, reverse=True):
        prefix = rid + "."
        if body.startswith(prefix):
            matched_result = by_id[rid]
            remainder = body[len(prefix) :]
            break
    if matched_result is None:
        if "." not in body:
            raise _token_error(
                narrative,
                offset,
                token,
                "值 token 必须写成 [[v:<result_id>.<path>]]",
                ["使用当前报告模型中存在的结果 id（例如 " + "、".join(sorted(by_id)[:3]) + "）"],
                exit_code=exit_code,
            )
        target_id, _ = body.split(".", 1)
        raise _token_error(
            narrative,
            offset,
            token,
            f"未找到结果标识 {target_id}（可能已失效、跨轨或不属于当前报告模型）",
            ["可用结果 id：" + ("、".join(sorted(by_id)) or "（无）")],
            exit_code=exit_code,
        )

    parts = [segment for segment in remainder.split(".") if segment]
    found, value = _lookup_path(matched_result, parts)
    if not found:
        # Also allow shorthand without the "values." prefix.
        found, value = _lookup_path(matched_result.get("values") or {}, parts)
    if not found:
        raise _token_error(
            narrative,
            offset,
            token,
            f"在结果 {matched_result['id']} 下找不到路径 {remainder}",
            [f"检查 {matched_result['id']} 的 values / sample 结构并修正路径"],
            exit_code=exit_code,
        )
    if isinstance(value, (dict, list)):
        raise _token_error(
            narrative,
            offset,
            token,
            f"路径 {remainder} 指向复合对象，不能直接渲染为标量数字",
            ["请继续下钻到具体标量字段，或改用 [[table:<table_id>]]"],
            exit_code=exit_code,
        )
    return _format_value(value)


def _render_markdown_table(table: Mapping[str, Any]) -> str:
    columns = [str(col) for col in (table.get("columns") or [])]
    rows = list(table.get("rows") or [])
    header = "| " + " | ".join(columns) + " |"
    separator = "| " + " | ".join("---" for _ in columns) + " |"
    body_lines = [
        "| " + " | ".join(_format_value(cell) for cell in row) + " |"
        for row in rows
    ]
    lines = [f"**表：{table['title']}**", "", header, separator, *body_lines]
    note = table.get("note")
    if note:
        lines.extend(["", f"*注：{note}*"])
    lines.append(f"*来源：{table['source']}*")
    return "\n".join(lines)


def _render_figure_block(figure: Mapping[str, Any]) -> str:
    num_prefix = f"{figure['figure_number']} " if figure.get("figure_number") else ""
    lines = [
        f"**图：{num_prefix}{figure['title']}**",
        "",
        f"- 横轴：{figure['x_label']}（{figure['x_unit']}）",
        f"- 纵轴：{figure['y_label']}（{figure['y_unit']}）",
        f"- 样本量/分母：n={figure['denominator']}",
        f"- 图注：{figure['caption']}",
        f"- 来源：{figure['source']}",
    ]
    return "\n".join(lines)


def _resolve_table_token(
    target_id: str,
    report_model: Mapping[str, Any],
    *,
    narrative: str,
    offset: int,
    token: str,
    exit_code: ExitCode | None = None,
) -> str:
    tables = list(report_model.get("tables") or [])
    exact = next((item for item in tables if str(item["id"]) == target_id), None)
    if exact is None:
        suffix_matches = [
            item for item in tables if str(item["id"]).endswith(":" + target_id)
        ]
        if len(suffix_matches) == 1:
            exact = suffix_matches[0]
        elif len(suffix_matches) > 1:
            raise _token_error(
                narrative,
                offset,
                token,
                f"表格标识“{target_id}”存在多个匹配：" + "、".join(str(x["id"]) for x in suffix_matches),
                ["请使用完整的 <artifact_id>:<table_id> 形式引用"],
                exit_code=exit_code,
            )
    if exact is None:
        available = "、".join(str(item["id"]) for item in tables) or "（无）"
        raise _token_error(
            narrative,
            offset,
            token,
            f"未找到表格 {target_id}",
            [f"可用表格 id：{available}"],
            exit_code=exit_code,
        )
    return _render_markdown_table(exact)


def _resolve_figure_token(
    target_id: str,
    report_model: Mapping[str, Any],
    *,
    narrative: str,
    offset: int,
    token: str,
    exit_code: ExitCode | None = None,
) -> str:
    figures = list(report_model.get("figures") or [])
    exact = next((item for item in figures if str(item["id"]) == target_id), None)
    if exact is None:
        available = "、".join(str(item["id"]) for item in figures) or "（无）"
        raise _token_error(
            narrative,
            offset,
            token,
            f"未找到图描述符 {target_id}",
            [f"在 report-spec.json 的 figures 中定义 {target_id}，或改用可用 id：{available}"],
            exit_code=exit_code,
        )
    return _render_figure_block(exact)


def _resolve_source_token(
    body: str,
    report_model: Mapping[str, Any],
    *,
    narrative: str,
    offset: int,
    token: str,
    exit_code: ExitCode | None = None,
) -> str:
    if ":" not in body:
        raise _token_error(
            narrative,
            offset,
            token,
            "来源 token 必须写成 [[source:<kind>:<id>]]",
            ["支持的 kind：input、plan、artifact、provenance"],
            exit_code=exit_code,
        )
    kind, target_id = body.split(":", 1)
    if kind not in _VALID_SOURCE_KINDS:
        raise _token_error(
            narrative,
            offset,
            token,
            f"未知的来源类别：{kind}",
            ["支持的 kind：input、plan、artifact、provenance"],
            exit_code=exit_code,
        )
    sources = report_model.get("sources") or {}
    if kind == "provenance":
        chain = [str(item) for item in (sources.get("provenance_chain") or [])]
        if target_id not in chain:
            raise _token_error(
                narrative,
                offset,
                token,
                f"provenance 链中不包含 {target_id}",
                ["可用 provenance 条目：" + ("、".join(chain) or "（无）")],
                exit_code=exit_code,
            )
        return f"`{target_id}`（provenance 链）"
    bucket_name = {"input": "inputs", "plan": "plans", "artifact": "artifacts"}[kind]
    items = list(sources.get(bucket_name) or [])
    matched = next((item for item in items if str(item.get("ref")) == target_id), None)
    if matched is None:
        available = "、".join(str(item.get("ref")) for item in items) or "（无）"
        raise _token_error(
            narrative,
            offset,
            token,
            f"当前报告来源中未找到 {kind} {target_id}（可能跨轨或已失效）",
            [f"可用 {kind} id：{available}"],
            exit_code=exit_code,
        )
    return f"`{matched['ref']}`（SHA-256: `{matched['sha256']}`）"


def _resolve_limitation_token(
    target_id: str,
    report_model: Mapping[str, Any],
    *,
    narrative: str,
    offset: int,
    token: str,
    exit_code: ExitCode | None = None,
) -> str:
    limitations = list(report_model.get("limitations") or [])
    matched = next((item for item in limitations if str(item.get("ref")) == target_id), None)
    if matched is None:
        available = "、".join(str(item.get("ref")) for item in limitations) or "（无）"
        raise _token_error(
            narrative,
            offset,
            token,
            f"未找到 active 限制项 {target_id}",
            [f"先用 mrp review limitation-add 登记该限制项，或改用可用 id：{available}"],
            exit_code=exit_code,
        )
    return f"**{matched['ref']}**：{matched['text']}"


def resolve_narrative_tokens(
    narrative: str,
    report_model: Mapping[str, Any],
    *,
    exit_code: ExitCode | None = None,
) -> tuple[str, str, dict[str, int]]:
    """Expand every ``[[...]]`` token and return ``(expanded, masked_prose, counts)``.

    ``masked_prose`` keeps exact line/column offsets of the original narrative
    while blanking resolved tokens so number traceability and placeholder scans
    only inspect agent-written prose.
    """

    counts: dict[str, int] = {
        "v": 0,
        "table": 0,
        "figure": 0,
        "source": 0,
        "limitation": 0,
    }
    expanded_parts: list[str] = []
    masked_parts: list[str] = []
    cursor = 0

    for match in _TOKEN_RE.finditer(narrative):
        prefix = narrative[cursor : match.start()]
        if "[[" in prefix:
            bad_pos = cursor + prefix.index("[[")
            raise _token_error(
                narrative,
                bad_pos,
                prefix[prefix.index("[[") : prefix.index("[[") + 20],
                "发现未闭合的 token 起始符 “[[”",
                ["补齐对应的 “]]” 或删除多余的 “[[”"],
                exit_code=exit_code,
            )
        expanded_parts.append(prefix)
        masked_parts.append(prefix)

        raw_token = match.group(0)
        inner = match.group(1).strip()
        if ":" not in inner:
            raise _token_error(
                narrative,
                match.start(),
                raw_token,
                "token 缺少类别前缀（支持 v/table/figure/source/limitation）",
                ["使用 [[v:...]]、[[table:...]]、[[figure:...]]、[[source:...]] 或 [[limitation:...]]"],
                exit_code=exit_code,
            )
        kind, body = inner.split(":", 1)
        kind = kind.strip()
        body = body.strip()
        if kind == "v":
            rendered = _resolve_value_token(
                body, report_model, narrative=narrative, offset=match.start(), token=raw_token, exit_code=exit_code
            )
        elif kind == "table":
            rendered = _resolve_table_token(
                body, report_model, narrative=narrative, offset=match.start(), token=raw_token, exit_code=exit_code
            )
        elif kind == "figure":
            rendered = _resolve_figure_token(
                body, report_model, narrative=narrative, offset=match.start(), token=raw_token, exit_code=exit_code
            )
        elif kind == "source":
            rendered = _resolve_source_token(
                body, report_model, narrative=narrative, offset=match.start(), token=raw_token, exit_code=exit_code
            )
        elif kind == "limitation":
            rendered = _resolve_limitation_token(
                body, report_model, narrative=narrative, offset=match.start(), token=raw_token, exit_code=exit_code
            )
        else:
            raise _token_error(
                narrative,
                match.start(),
                raw_token,
                f"未知的 token 类别：{kind}",
                ["仅支持 v、table、figure、source、limitation 五类 token"],
                exit_code=exit_code,
            )
        counts[kind] += 1
        expanded_parts.append(f"{checks.AUTO_START}{rendered}{checks.AUTO_END}")
        masked_parts.append(_blank_preserving_newlines(raw_token))
        cursor = match.end()

    tail = narrative[cursor:]
    if "[[" in tail:
        bad_pos = cursor + tail.index("[[")
        raise _token_error(
            narrative,
            bad_pos,
            tail[tail.index("[[") : tail.index("[[") + 20],
            "发现未闭合的 token 起始符 “[[”",
            ["补齐对应的 “]]” 或删除多余的 “[[”"],
            exit_code=exit_code,
        )
    expanded_parts.append(tail)
    masked_parts.append(tail)
    return "".join(expanded_parts), "".join(masked_parts), counts


def _wrap_auto(content: str) -> str:
    if not content.strip():
        return ""
    return f"{checks.AUTO_START}\n{content.strip()}\n{checks.AUTO_END}"


def _build_meta_block(report_model: Mapping[str, Any]) -> str:
    meta = report_model["meta"]
    lines = [
        f"- 模板：`{meta['profile']}`",
        f"- 发布类别：`{meta['release_class'] or '未指定'}`",
        f"- 数据来源轨道：`{meta['data_origin']}`",
        f"- 生成时间：`{meta['generated_at']}`",
        f"- 软件版本：`{meta['software_version']}`",
        f"- 报告模型快照：`{report_model['snapshot_sha256']}`",
    ]
    return _wrap_auto("\n".join(lines))


def _build_simulated_notice(
    report_model: Mapping[str, Any],
    *,
    force_include: bool = False,
) -> str:
    meta = report_model["meta"]
    if not (
        force_include
        or meta.get("data_origin") == "simulated"
        or meta.get("release_class") == "rehearsal"
    ):
        return ""
    body = (
        "> **模拟演练声明（rehearsal）**：本报告基于模拟数据生成，仅用于流程演练与方法校验，"
        "不得作为真实市场证据（evidence）发布或对外引用。"
    )
    return _wrap_auto(body)


def _build_execution_disclosure_block(report_model: Mapping[str, Any]) -> str:
    non_ok = [
        item
        for item in (report_model.get("results") or [])
        if item.get("status") in ("partial", "failed")
    ]
    if not non_ok:
        return ""
    lines = [
        "## 执行状态与失败项披露",
        "",
        "以下方法或模型未完全成功，已按要求强制列出，禁止隐瞒：",
        "",
        "| 标识 | 方法/模型 | 状态 | 失败原因 |",
        "| --- | --- | --- | --- |",
    ]
    for item in non_ok:
        reason = str(item.get("failure_reason") or "未提供失败原因").replace("|", "\\|")
        lines.append(f"| {item['id']} | {item['method']} | {item['status']} | {reason} |")
    return _wrap_auto("\n".join(lines))


def _build_symbols_block(symbols: Sequence[Mapping[str, Any]]) -> str:
    if not symbols:
        return ""
    lines = [
        "## 公式符号定义表",
        "",
        "| 符号 | 定义 | 单位/约定 |",
        "| --- | --- | --- |",
    ]
    for item in symbols:
        unit = item.get("unit") or "—"
        lines.append(f"| ${str(item['symbol']).strip('$')}$ | {item['definition']} | {unit} |")
    return _wrap_auto("\n".join(lines))


def _build_limitations_block(
    report_model: Mapping[str, Any],
    *,
    inference_boundary: str | None = None,
) -> str:
    lines: list[str] = []
    if inference_boundary and inference_boundary.strip():
        lines.append(f"**推断边界**：{inference_boundary.strip()}")
        lines.append("")
    limitations = list(report_model.get("limitations") or [])
    if limitations:
        for item in limitations:
            lines.append(f"- **{item['ref']}**：{item['text']}")
    else:
        lines.append("当前无登记的 active 限制项。")
    return _wrap_auto("\n".join(lines))


def _build_sources_block(report_model: Mapping[str, Any]) -> str:
    sources = report_model["sources"]
    lines = [f"- 发布类别：`{sources.get('release_class') or '未指定'}`"]
    chain = list(sources.get("provenance_chain") or [])
    lines.append("- Provenance 链：" + (" → ".join(f"`{item}`" for item in chain) if chain else "（无）"))
    lines.append("")
    if sources.get("inputs"):
        lines.extend(["### 输入数据", "", "| 标识 | 来源 | SHA-256 |", "| --- | --- | --- |"])
        for item in sources["inputs"]:
            lines.append(f"| {item['ref']} | {item['origin']} | `{item['sha256']}` |")
        lines.append("")
    if sources.get("plans"):
        lines.extend(["### 已确认计划", "", "| 标识 | SHA-256 |", "| --- | --- |"])
        for item in sources["plans"]:
            lines.append(f"| {item['ref']} | `{item['sha256']}` |")
        lines.append("")
    if sources.get("artifacts"):
        lines.extend(["### 结果产物", "", "| 标识 | SHA-256 |", "| --- | --- |"])
        for item in sources["artifacts"]:
            lines.append(f"| {item['ref']} | `{item['sha256']}` |")
    return _wrap_auto("\n".join(lines).strip())


def compose_report(
    report_model: Mapping[str, Any],
    narrative: str,
    spec: Mapping[str, Any],
    *,
    exit_code: ExitCode | None = None,
) -> dict[str, Any]:
    """Compose Markdown report from model, narrative and spec, running all checks."""

    profile = str(report_model["meta"]["profile"])
    template = load_template(profile)
    expanded_narrative, masked_narrative, token_counts = resolve_narrative_tokens(
        narrative,
        report_model,
        exit_code=exit_code,
    )

    checks.check_placeholders(masked_narrative, object_name="narrative", exit_code=exit_code)
    checks.check_number_traceability(
        masked_narrative, report_model, object_name="narrative", exit_code=exit_code
    )
    checks.check_math_symbols(
        narrative, spec.get("symbols") or (), object_name="report-spec.symbols", exit_code=exit_code
    )
    checks.check_weighted_consistency(
        masked_narrative, report_model, object_name="narrative", exit_code=exit_code
    )

    replacements = {
        "{{title}}": str(report_model["meta"]["title"]),
        "{{meta_block}}": _build_meta_block(report_model),
        "{{simulated_notice}}": _build_simulated_notice(
            report_model,
            force_include=bool(spec.get("include_simulated_notice")),
        ),
        "{{narrative}}": expanded_narrative.strip(),
        "{{execution_disclosure_block}}": _build_execution_disclosure_block(report_model),
        "{{symbols_block}}": _build_symbols_block(spec.get("symbols") or ()),
        "{{limitations_block}}": _build_limitations_block(
            report_model,
            inference_boundary=spec.get("inference_boundary"),
        ),
        "{{sources_block}}": _build_sources_block(report_model),
    }
    composed = template
    for marker, content in replacements.items():
        composed = composed.replace(marker, content)
    composed = re.sub(r"\n{3,}", "\n\n", composed).strip() + "\n"

    checks.check_structure_and_coverage(
        composed,
        masked_narrative,
        report_model,
        require_sections=spec.get("require_sections") or (),
        exit_code=exit_code,
    )
    checks.check_disclosures(composed, report_model, exit_code=exit_code)
    checks.check_sources_complete(composed, report_model, exit_code=exit_code)

    return {
        "markdown": composed,
        "token_counts": token_counts,
        "disclosed_limitations": [str(item["ref"]) for item in (report_model.get("limitations") or [])],
    }


def verify_composed_report(
    markdown: str,
    report_model: Mapping[str, Any],
    *,
    object_name: str = "report",
    exit_code: ExitCode = ExitCode.ACCEPTANCE_FAILED,
) -> dict[str, Any]:
    """Run acceptance checks on an already composed report Markdown document."""

    prose = checks.mask_auto_blocks(markdown)
    checks.check_placeholders(prose, object_name=object_name, exit_code=exit_code)
    checks.check_number_traceability(
        prose, report_model, object_name=object_name, exit_code=exit_code
    )
    checks.check_weighted_consistency(
        prose, report_model, object_name=object_name, exit_code=exit_code
    )
    checks.check_structure_and_coverage(
        markdown, prose, report_model, exit_code=exit_code
    )
    checks.check_disclosures(markdown, report_model, exit_code=exit_code)
    checks.check_sources_complete(markdown, report_model, exit_code=exit_code)
    return {
        "ok": True,
        "object": object_name,
        "checks": [
            "placeholders",
            "number_traceability",
            "weighted_consistency",
            "structure_and_coverage",
            "disclosures",
            "sources_complete",
        ],
    }
