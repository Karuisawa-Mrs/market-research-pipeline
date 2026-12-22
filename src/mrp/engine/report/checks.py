"""Validation checks for composed reports (Step 8, design section 7.2-7.4).

Every check accepts an ``exit_code`` override so ``report compose`` reports
exit 2 (input error) while ``report check`` / release acceptance reports
exit 5 (acceptance gate failure) using the exact same rules.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode

__all__ = [
    "AUTO_END",
    "AUTO_START",
    "check_disclosures",
    "check_math_symbols",
    "check_number_traceability",
    "check_placeholders",
    "check_sources_complete",
    "check_structure_and_coverage",
    "check_weighted_consistency",
    "find_placeholders",
    "find_untraceable_numbers",
    "mask_auto_blocks",
    "strip_auto_markers",
]

AUTO_START = "<!-- mrp:auto:start -->"
AUTO_END = "<!-- mrp:auto:end -->"

_AUTO_BLOCK_RE = re.compile(
    re.escape(AUTO_START) + r".*?" + re.escape(AUTO_END),
    re.DOTALL,
)
_FENCED_CODE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_DISPLAY_MATH_RE = re.compile(r"\$\$.*?\$\$", re.DOTALL)
_INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

_HEADING_NUMBER_RE = re.compile(r"(?m)^(#{1,6}\s+)(\d+(?:\.\d+)*\.?\s+)")
_ORDERED_LIST_RE = re.compile(r"(?m)^(\s*)(\d+\.)(\s+)")
_ID_TOKEN_RE = re.compile(
    r"\b(?:AR|PL|IN|D|U|L|RV|F|M)-\d+\b|\bRUN-[A-Za-z0-9-]+\b|\b[0-9a-f]{16,64}\b"
)
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.])(-?\d+(?:,\d{3})*(?:\.\d+)?)(%)?(?![A-Za-z0-9_])")

_BRACKET_PLACEHOLDER_RE = re.compile(
    r"\[(?:TODO|TBD|FIXME|PLACEHOLDER|待补充|待填写|待完善|待确认|此处补充|此处填写|此处插入)\]",
    re.IGNORECASE,
)
_ANGLE_PLACEHOLDER_RE = re.compile(r"<(?!https?://|mailto:|/?mrp\b)([^<>\n]{1,60})>")
_NATURAL_PLACEHOLDER_RE = re.compile(
    r"(?:待补充|待填写|待完善|待确认|此处补充|此处填写|此处插入|执行后引用|见后文补|暂略)"
    r"|\b(?:TODO|TBD|FIXME|XXX+|lorem\s+ipsum)\b",
    re.IGNORECASE,
)

_PERCENT_KEY_HINTS = ("percent", "pct", "mape", "coverage", "rate_pct", "%")
_LATEX_IGNORED_COMMANDS = frozenset(
    {
        "frac",
        "dfrac",
        "tfrac",
        "sum",
        "prod",
        "int",
        "sqrt",
        "log",
        "ln",
        "exp",
        "min",
        "max",
        "arg",
        "lim",
        "inf",
        "sup",
        "hat",
        "bar",
        "tilde",
        "vec",
        "mathbf",
        "mathcal",
        "mathbb",
        "left",
        "right",
        "big",
        "Big",
        "cdot",
        "times",
        "div",
        "pm",
        "mp",
        "le",
        "leq",
        "ge",
        "geq",
        "neq",
        "ne",
        "approx",
        "equiv",
        "sim",
        "in",
        "notin",
        "mid",
        "quad",
        "qquad",
        "begin",
        "end",
        "text",
        "mathrm",
        "operatorname",
    }
)
_TEXT_CMD_RE = re.compile(r"\\(?:text|mathrm|operatorname)\{[^{}]*\}")
_GREEK_CMD_RE = re.compile(r"\\[A-Za-z]+")
_SUBSCRIPT_SYMBOL_RE = re.compile(r"\b([A-Za-z])_\{([^{}]+)\}")
_SINGLE_VAR_RE = re.compile(r"(?<![\\A-Za-z])([A-Za-z])(?![A-Za-z])")

_NEGATED_WEIGHT_RE = re.compile(r"(?:未|不|非|无)(?:做|采用|使用)?加权")
_WEIGHTED_CLAIM_RE = re.compile(r"加权估计|加权均值|加权结果|已加权|按权重估计")


def _blank_preserving_newlines(text: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in text)


def _apply_mask(text: str, pattern: re.Pattern[str]) -> str:
    return pattern.sub(lambda m: _blank_preserving_newlines(m.group(0)), text)


def mask_auto_blocks(text: str) -> str:
    """Replace deterministic auto-generated blocks with spaces, keeping line/col."""

    return _apply_mask(text, _AUTO_BLOCK_RE)


def strip_auto_markers(text: str) -> str:
    """Remove HTML auto-block markers while preserving rendered content."""

    return text.replace(AUTO_START + "\n", "").replace("\n" + AUTO_END, "").replace(AUTO_START, "").replace(AUTO_END, "")


def _mask_non_prose(text: str, *, mask_math: bool = True) -> str:
    masked = _apply_mask(text, _FENCED_CODE_RE)
    masked = _apply_mask(masked, _INLINE_CODE_RE)
    if mask_math:
        masked = _apply_mask(masked, _DISPLAY_MATH_RE)
        masked = _apply_mask(masked, _INLINE_MATH_RE)
    masked = _apply_mask(masked, _HTML_COMMENT_RE)
    return masked


def _line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_newline = text.rfind("\n", 0, offset)
    col = offset - last_newline
    return line, col


def _context_snippet(text: str, start: int, end: int, radius: int = 18) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return text[lo:hi].replace("\n", " ").strip()


def find_placeholders(text: str) -> list[dict[str, Any]]:
    """Return every placeholder match with line, column, text and context."""

    masked = _mask_non_prose(text, mask_math=True)
    hits: list[dict[str, Any]] = []
    seen_spans: set[tuple[int, int]] = set()
    for kind, pattern in (
        ("bracket", _BRACKET_PLACEHOLDER_RE),
        ("angle", _ANGLE_PLACEHOLDER_RE),
        ("natural_language", _NATURAL_PLACEHOLDER_RE),
    ):
        for match in pattern.finditer(masked):
            span = (match.start(), match.end())
            if any(start <= span[0] and span[1] <= end for start, end in seen_spans):
                continue
            if kind == "angle":
                inner = match.group(1).strip()
                if not inner or inner.isdigit():
                    continue
            seen_spans.add(span)
            line, col = _line_col(text, span[0])
            hits.append(
                {
                    "kind": kind,
                    "text": text[span[0] : span[1]],
                    "line": line,
                    "column": col,
                    "context": _context_snippet(text, span[0], span[1]),
                }
            )
    hits.sort(key=lambda item: (item["line"], item["column"]))
    return hits


def check_placeholders(
    text: str,
    *,
    object_name: str = "narrative",
    exit_code: ExitCode | None = None,
) -> None:
    """Refuse any placeholder text in prose."""

    hits = find_placeholders(text)
    if not hits:
        return
    first = hits[0]
    summary = "、".join(f"L{item['line']}:{item['column']} {item['text']}" for item in hits[:5])
    raise MrpError(
        ErrorCode.REPORT_PLACEHOLDER,
        object=f"{object_name}:{first['line']}:{first['column']}",
        reason=f"报告正文包含未清理的占位内容：{summary}",
        fix=[
            "删除所有占位标记并替换为真实研究叙述或运行时 [[v:...]] / [[table:...]] token",
            "如某项确属未完成事项，请先完成分析或登记为 active 限制项后用 [[limitation:L-xxx]] 引用",
        ],
        details={"placeholders": hits},
        exit_code=exit_code,
    )


def _format_variants(value: float) -> set[str]:
    variants: set[str] = set()
    if not math.isfinite(value):
        return variants
    if abs(value - round(value)) <= 1e-12:
        whole = int(round(value))
        variants.add(str(whole))
        variants.add(f"{whole:,}")
    for decimals in range(1, 7):
        formatted = f"{value:.{decimals}f}"
        variants.add(formatted)
        stripped = formatted.rstrip("0").rstrip(".")
        if stripped:
            variants.add(stripped)
        if abs(value) >= 1000:
            variants.add(f"{value:,.{decimals}f}")
    return variants


def _is_percent_context(key: str) -> bool:
    lowered = key.lower()
    return any(hint in lowered for hint in _PERCENT_KEY_HINTS)


def _collect_numeric_entries(
    obj: Any,
    *,
    token_prefix: str,
    source: str,
    key_hint: str,
    out: list[dict[str, Any]],
) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        numeric = float(obj)
        if math.isfinite(numeric):
            out.append(
                {
                    "value": numeric,
                    "token": token_prefix,
                    "source": source,
                    "percent": _is_percent_context(key_hint),
                    "variants": _format_variants(numeric),
                }
            )
        return
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            child_key = str(key)
            if isinstance(obj, Mapping) and child_key in ("artifact_id", "method_id", "model_id"):
                continue
            _collect_numeric_entries(
                value,
                token_prefix=f"{token_prefix}.{child_key}",
                source=source,
                key_hint=child_key,
                out=out,
            )
        return
    if isinstance(obj, list):
        for index, item in enumerate(obj):
            _collect_numeric_entries(
                item,
                token_prefix=f"{token_prefix}.{index}",
                source=source,
                key_hint=key_hint,
                out=out,
            )


def _build_traceable_entries(
    report_model: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    model_entries: list[dict[str, Any]] = []
    for result in report_model.get("results") or []:
        rid = str(result.get("id") or "")
        local: list[dict[str, Any]] = []
        _collect_numeric_entries(
            result.get("values") or {},
            token_prefix=f"{rid}",
            source=rid,
            key_hint="",
            out=local,
        )
        if result.get("sample") is not None:
            _collect_numeric_entries(
                result.get("sample"),
                token_prefix=f"{rid}.sample",
                source=rid,
                key_hint="sample",
                out=local,
            )
        for item in local:
            item["token"] = f"[[v:{item['token']}]]"
        model_entries.extend(local)

    for table in report_model.get("tables") or []:
        tid = str(table.get("id") or "")
        columns = list(table.get("columns") or [])
        for row_idx, row in enumerate(table.get("rows") or []):
            if not isinstance(row, list):
                continue
            for col_idx, cell in enumerate(row):
                col_name = str(columns[col_idx]) if col_idx < len(columns) else ""
                if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                    numeric = float(cell)
                    if math.isfinite(numeric):
                        model_entries.append(
                            {
                                "value": numeric,
                                "token": f"[[table:{tid}]]",
                                "source": f"{tid}[{row_idx},{col_name}]",
                                "percent": _is_percent_context(col_name),
                                "variants": _format_variants(numeric),
                            }
                        )

    for figure in report_model.get("figures") or []:
        fid = str(figure.get("id") or "")
        denom = figure.get("denominator")
        if isinstance(denom, int) and not isinstance(denom, bool):
            model_entries.append(
                {
                    "value": float(denom),
                    "token": f"[[figure:{fid}]]",
                    "source": f"{fid}.denominator",
                    "percent": False,
                    "variants": _format_variants(float(denom)),
                }
            )

    allowed_entries: list[dict[str, Any]] = []
    for item in report_model.get("allowed_numbers") or []:
        raw = str(item.get("value") or "").strip()
        is_pct = raw.endswith("%")
        num_str = raw[:-1].strip() if is_pct else raw
        parsed: float | None = None
        try:
            parsed = float(num_str.replace(",", ""))
        except ValueError:
            parsed = None
        allowed_entries.append(
            {
                "raw": raw,
                "percent": is_pct,
                "value": parsed,
                "source": str(item.get("source") or ""),
                "reason": str(item.get("reason") or ""),
            }
        )
    return model_entries, allowed_entries


def _nearest_candidates(
    target: float,
    model_entries: Sequence[Mapping[str, Any]],
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    ranked: list[tuple[float, dict[str, Any]]] = []
    seen: set[tuple[str, float]] = set()
    for entry in model_entries:
        value = float(entry["value"])
        key = (str(entry["token"]), round(value, 6))
        if key in seen:
            continue
        seen.add(key)
        ranked.append(
            (
                abs(value - target),
                {
                    "value": value,
                    "token": entry["token"],
                    "source": entry["source"],
                },
            )
        )
    ranked.sort(key=lambda pair: pair[0])
    return [item for _, item in ranked[:limit]]


def _mask_for_number_scan(text: str) -> str:
    masked = _mask_non_prose(text, mask_math=True)
    masked = _HEADING_NUMBER_RE.sub(
        lambda m: m.group(1) + _blank_preserving_newlines(m.group(2)),
        masked,
    )
    masked = _ORDERED_LIST_RE.sub(
        lambda m: m.group(1) + _blank_preserving_newlines(m.group(2)) + m.group(3),
        masked,
    )
    masked = _apply_mask(masked, _ID_TOKEN_RE)
    return masked


def find_untraceable_numbers(
    text: str,
    report_model: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Return every hand-typed Arabic number that cannot be traced to the model."""

    model_entries, allowed_entries = _build_traceable_entries(report_model)
    masked = _mask_for_number_scan(text)
    issues: list[dict[str, Any]] = []

    for match in _NUMBER_RE.finditer(masked):
        raw_num = match.group(1)
        pct = bool(match.group(2))
        full_text = match.group(0)
        try:
            numeric = float(raw_num.replace(",", ""))
        except ValueError:
            continue

        matched = False
        unit_mismatch_candidate: dict[str, Any] | None = None

        for allowed in allowed_entries:
            if allowed["percent"] != pct:
                continue
            if allowed["raw"] == full_text or (
                allowed["value"] is not None and abs(float(allowed["value"]) - numeric) <= 1e-9
            ):
                matched = True
                break

        if not matched:
            for entry in model_entries:
                if pct:
                    if entry["percent"] and (
                        raw_num in entry["variants"] or abs(float(entry["value"]) - numeric) <= 1e-6
                    ):
                        matched = True
                        break
                    if (
                        not entry["percent"]
                        and unit_mismatch_candidate is None
                        and abs(float(entry["value"]) - (numeric / 100.0)) <= 1e-6
                    ):
                        unit_mismatch_candidate = entry
                else:
                    if raw_num in entry["variants"] or abs(float(entry["value"]) - numeric) <= 1e-9:
                        matched = True
                        break

        if matched:
            continue
        line, col = _line_col(text, match.start())
        candidates = (
            [
                {
                    "value": unit_mismatch_candidate["value"],
                    "token": unit_mismatch_candidate["token"],
                    "source": unit_mismatch_candidate["source"],
                }
            ]
            if unit_mismatch_candidate is not None
            else _nearest_candidates(numeric, model_entries)
        )
        issues.append(
            {
                "value": full_text,
                "line": line,
                "column": col,
                "context": _context_snippet(text, match.start(), match.end()),
                "unit_mismatch": unit_mismatch_candidate is not None,
                "candidates": candidates,
            }
        )
    return issues


def check_number_traceability(
    text: str,
    report_model: Mapping[str, Any],
    *,
    object_name: str = "narrative",
    exit_code: ExitCode | None = None,
) -> None:
    """Refuse hand-typed numbers not traceable to ``report_model`` or ``allowed_numbers``."""

    issues = find_untraceable_numbers(text, report_model)
    if not issues:
        return
    first = issues[0]
    hint = ""
    if first["unit_mismatch"]:
        hint = "（疑似百分比与小数单位不一致）"
    candidates = first["candidates"]
    fixes = [
        f"将 L{first['line']}:{first['column']} 的“{first['value']}”替换为运行时 token（如 [[v:...]]）",
        "若该数字属于背景年份、量表界限或参考文献年份等字面数字，请带 source 与 reason 写入 report-spec.json 的 allowed_numbers",
    ]
    if candidates:
        fixes.insert(
            0,
            "最近候选来源：" + "；".join(f"{c['token']}={c['value']}" for c in candidates),
        )
    raise MrpError(
        ErrorCode.REPORT_NUMBER_UNTRACEABLE,
        object=f"{object_name}:{first['line']}:{first['column']}",
        reason=f"报告正文包含不可溯源的手写数字“{first['value']}”{hint}，上下文：{first['context']}",
        fix=fixes,
        details={"untraceable": issues},
        exit_code=exit_code,
    )


def _normalize_symbol(symbol: str) -> str:
    return re.sub(r"\s+", "", symbol).strip("$")


def _extract_math_symbols(text: str) -> list[str]:
    cleaned = _apply_mask(text, _FENCED_CODE_RE)
    cleaned = _apply_mask(cleaned, _INLINE_CODE_RE)
    blocks = [m.group(0) for m in _DISPLAY_MATH_RE.finditer(cleaned)]
    cleaned_no_display = _apply_mask(cleaned, _DISPLAY_MATH_RE)
    blocks.extend(m.group(0) for m in _INLINE_MATH_RE.finditer(cleaned_no_display))
    if not blocks:
        return []

    found: list[str] = []
    seen: set[str] = set()
    for block in blocks:
        expr = block.strip("$")
        expr = _TEXT_CMD_RE.sub(" ", expr)
        for match in _SUBSCRIPT_SYMBOL_RE.finditer(expr):
            sym = f"{match.group(1)}_{{{match.group(2)}}}"
            norm = _normalize_symbol(sym)
            if norm not in seen:
                seen.add(norm)
                found.append(norm)
        expr_no_sub = _SUBSCRIPT_SYMBOL_RE.sub(" ", expr)
        for cmd in _GREEK_CMD_RE.findall(expr_no_sub):
            name = cmd[1:]
            if name in _LATEX_IGNORED_COMMANDS:
                continue
            if cmd not in seen:
                seen.add(cmd)
                found.append(cmd)
        expr_no_cmd = _GREEK_CMD_RE.sub(" ", expr_no_sub)
        for var in _SINGLE_VAR_RE.findall(expr_no_cmd):
            if var not in seen:
                seen.add(var)
                found.append(var)
    return found


def check_math_symbols(
    text: str,
    symbols: Sequence[Mapping[str, Any]] | None,
    *,
    object_name: str = "report-spec.symbols",
    exit_code: ExitCode | None = None,
) -> None:
    """Require every symbol used in math formulas to be defined in ``symbols``."""

    used = _extract_math_symbols(text)
    if not used:
        return
    defined = {_normalize_symbol(str(item.get("symbol") or "")) for item in (symbols or [])}
    missing = [sym for sym in used if sym not in defined]
    if missing:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=object_name,
            reason="报告公式使用了未在符号表中定义的符号：" + "、".join(missing),
            fix=[
                "在 report-spec.json 的 symbols 中补充上述符号的定义与单位（例如分位数约定）",
                "或移除正文中多余的未定义公式符号",
            ],
            details={"missing_symbols": missing, "used_symbols": used},
            exit_code=exit_code,
        )


def check_weighted_consistency(
    narrative_text: str,
    report_model: Mapping[str, Any],
    *,
    object_name: str = "narrative",
    exit_code: ExitCode | None = None,
) -> None:
    """Reject claims of weighted estimation when every result is unweighted."""

    results = list(report_model.get("results") or [])
    if not results:
        return
    any_weighted = any(
        bool((item.get("sample") or {}).get("weighted"))
        for item in results
    )
    if any_weighted:
        return
    prose = _mask_non_prose(narrative_text)
    prose = _NEGATED_WEIGHT_RE.sub(lambda m: _blank_preserving_newlines(m.group(0)), prose)
    match = _WEIGHTED_CLAIM_RE.search(prose)
    if match:
        line, col = _line_col(narrative_text, match.start())
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=f"{object_name}:{line}:{col}",
            reason=f"叙述声称“{match.group(0)}”，但报告模型中所有结果均为未加权（weighted=false）",
            fix=[
                "修正叙述措辞，明确说明结果为未加权估计",
                "若实际需要加权估计，请重跑含 weighted_estimate 的分析计划后再组合报告",
            ],
            details={"claim": match.group(0), "line": line, "column": col},
            exit_code=exit_code,
        )


def check_structure_and_coverage(
    composed_text: str,
    narrative_text: str,
    report_model: Mapping[str, Any],
    *,
    require_sections: Sequence[str] = (),
    exit_code: ExitCode | None = None,
) -> None:
    """Ensure required sections are non-empty and result types are covered."""

    if not narrative_text.strip():
        raise MrpError(
            ErrorCode.REPORT_PLACEHOLDER,
            object="narrative",
            reason="报告叙述文本为空，无法生成包含解释与讨论的完整报告",
            fix=["在 narrative.md 中撰写研究背景、结果解读与建议，并引用运行时 token"],
            exit_code=exit_code,
        )

    for section in require_sections:
        heading_pattern = re.compile(
            r"(?m)^#{1,6}\s+" + re.escape(section.strip()) + r"\s*$"
        )
        match = heading_pattern.search(composed_text)
        if match is None:
            raise MrpError(
                ErrorCode.REPORT_PLACEHOLDER,
                object=f"section:{section}",
                reason=f"报告缺少必需章节“{section}”",
                fix=[f"在 narrative.md 中添加章节标题“## {section}”并填写内容"],
                exit_code=exit_code,
            )
        rest = composed_text[match.end() :]
        next_heading = re.search(r"(?m)^#{1,6}\s+", rest)
        body = rest[: next_heading.start()] if next_heading else rest
        body_plain = strip_auto_markers(body).strip()
        if not body_plain:
            raise MrpError(
                ErrorCode.REPORT_PLACEHOLDER,
                object=f"section:{section}",
                reason=f"报告必需章节“{section}”内容为空",
                fix=[f"为章节“{section}”补充内容或运行时 token"],
                exit_code=exit_code,
            )

    results = list(report_model.get("results") or [])
    tables = list(report_model.get("tables") or [])
    has_analysis = any(
        not ((item.get("values") or {}).get("model_id"))
        for item in results
    )
    has_forecast = any(
        bool((item.get("values") or {}).get("model_id"))
        for item in results
    )
    if has_analysis and not tables and not any((item.get("values") or {}).get("estimates") for item in results):
        raise MrpError(
            ErrorCode.REPORT_PLACEHOLDER,
            object="results",
            reason="报告包含分析结果产物，但既无结果表也无估计值",
            fix=["确认分析结果产物包含有效的 estimates 或 tables 后重试"],
            exit_code=exit_code,
        )
    if has_forecast:
        has_comp = any(str(t.get("id", "")).endswith(":comparison") for t in tables)
        has_fc = any(str(t.get("id", "")).endswith(":forecast") for t in tables)
        if not (has_comp and has_fc):
            raise MrpError(
                ErrorCode.REPORT_PLACEHOLDER,
                object="forecast",
                reason="报告包含预测结果，但缺少模型比较表或最终预测表",
                fix=["确认预测结果产物完整包含回测 comparison 与最终 forecast_rows"],
                exit_code=exit_code,
            )


def check_disclosures(
    composed_text: str,
    report_model: Mapping[str, Any],
    *,
    exit_code: ExitCode | None = None,
) -> None:
    """Verify forced simulated/rehearsal, partial/failed and limitation disclosures."""

    meta = report_model.get("meta") or {}
    if meta.get("data_origin") == "simulated" or meta.get("release_class") == "rehearsal":
        if "模拟" not in composed_text or ("演练" not in composed_text and "rehearsal" not in composed_text.lower()):
            raise MrpError(
                ErrorCode.REPORT_PLACEHOLDER,
                object="disclosure:simulated",
                reason="模拟/演练报告缺少强制的模拟演练声明",
                fix=["保留模板自动生成的模拟演练声明块，不要移除模拟标记"],
                exit_code=exit_code,
            )

    for result in report_model.get("results") or []:
        status = str(result.get("status") or "")
        if status in ("partial", "failed"):
            rid = str(result.get("id") or "")
            reason = str(result.get("failure_reason") or "")
            missing_parts = [
                part
                for label, part in (("id", rid), ("status", status), ("failure_reason", reason))
                if part and part not in composed_text
            ]
            if missing_parts:
                raise MrpError(
                    ErrorCode.REPORT_PLACEHOLDER,
                    object=f"disclosure:{rid}",
                    reason=f"结果 {rid} 状态为 {status}，但报告未完整披露其标识、状态或失败原因",
                    fix=["保留模板自动生成的执行状态与失败披露块，禁止隐瞒 partial/failed 结果"],
                    details={"result_id": rid, "missing": missing_parts},
                    exit_code=exit_code,
                )

    for limitation in report_model.get("limitations") or []:
        ref = str(limitation.get("ref") or "")
        text = str(limitation.get("text") or "")
        if ref not in composed_text or text not in composed_text:
            raise MrpError(
                ErrorCode.LIMITATION_UNDISCLOSED,
                object=f"limitation:{ref}",
                reason=f"active 限制项 {ref} 未完整写入报告正文",
                fix=["保留模板自动生成的限制说明块，或使用 [[limitation:" + ref + "]] 引用"],
                details={"limitation_id": ref},
                exit_code=exit_code,
            )


def check_sources_complete(
    composed_text: str,
    report_model: Mapping[str, Any],
    *,
    exit_code: ExitCode | None = None,
) -> None:
    """Verify every registered input, plan, artifact hash and release_class appears."""

    sources = report_model.get("sources") or {}
    missing: list[str] = []
    for section in ("inputs", "plans", "artifacts"):
        for item in sources.get(section) or []:
            ref = str(item.get("ref") or "")
            digest = str(item.get("sha256") or "")
            if ref and ref not in composed_text:
                missing.append(ref)
            if digest and digest not in composed_text:
                missing.append(f"{ref}@{digest[:12]}")
    for chain_item in sources.get("provenance_chain") or []:
        text = str(chain_item)
        if text and text not in composed_text:
            missing.append(f"chain:{text}")
    release_class = sources.get("release_class")
    if release_class and str(release_class) not in composed_text:
        missing.append(f"release_class:{release_class}")
    if missing:
        raise MrpError(
            ErrorCode.REPORT_PLACEHOLDER,
            object="sources",
            reason="报告来源章节缺少必要的数据/计划/产物哈希或发布类别：" + "、".join(missing[:8]),
            fix=["保留模板自动生成的数据与产物来源块，不要手动删减哈希或 provenance 链"],
            details={"missing": missing},
            exit_code=exit_code,
        )
