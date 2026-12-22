"""Native DOCX rendering, layout repair and structural validation (Step 9).

Two rendering paths exist:

* Markdown sources (research design, sampling plan, composed report) go through
  Pandoc so LaTeX math becomes native Word OMML equations.
* Questionnaires are built directly with python-docx from the confirmed plan,
  sharing the semantic validator in :mod:`mrp.algorithms.questionnaire`.

Both paths finish in the same repair and validation layer, which fixes the
S1-10 layout defects (empty TOC, missing table borders, desynchronised
``tblGrid`` / cell widths, cramped matrix columns, stranded headings) and
verifies the produced package before anything is registered.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from mrp.algorithms.questionnaire import validate_questionnaire_spec
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.engine.render.reference import PANDOC_COMPACT_STYLE, TABLE_BORDER_COLOR
from mrp.engine.render.safety import (
    MAX_DOCX_BYTES,
    docx_relationship_violations,
    ensure_markdown_size,
    sanitize_markdown_ast,
    zip_package_violations,
)
from mrp.engine.render.tokens import unbreakable_tokens
from mrp.resources import resource_as_file, resource_exists

SIMULATION_MARKER = "模拟数据演练版"
DOCUMENT_KINDS: tuple[str, ...] = (
    "research-design",
    "questionnaire",
    "sampling-fieldwork",
    "report",
)
IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
PLACEHOLDER_PATTERN = re.compile(r"\[(?:TODO|TBD)\]|<(?=\S)[^<>\n]{0,47}\S>", re.IGNORECASE)
_FENCED_CODE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$", re.DOTALL | re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1", re.DOTALL)
_MATH_SPAN_RE = re.compile(r"\$\$.*?\$\$|(?<!\$)\$(?!\$).*?(?<!\$)\$", re.DOTALL)
MATH_NAMESPACE = "http://schemas.openxmlformats.org/officeDocument/2006/math"
WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TWIPS_PER_CM = 1440 / 2.54
MATRIX_FIRST_COLUMN_CM = 7.0
MATRIX_TOTAL_WIDTH_CM = 15.5
#: Conservative DejaVu Serif 9 pt advance widths (twips) by character class,
#: plus nominal cell side padding. Linux LibreOffice substitutes DejaVu Serif
#: for tables when the Windows reference fonts are absent; a flat 100-twip or
#: lower-floor estimate fits Windows but splits numeric columns and hashes on
#: Linux. Digits and lowercase glyph advance widths dominate numeric tables.
_TABLE_SIDE_MARGIN_TWIPS = 100
_TABLE_CELL_PADDING_TWIPS = 2 * _TABLE_SIDE_MARGIN_TWIPS
_MIN_READABLE_COLUMN_TWIPS = 800
# Character-metric estimates plus explicit padding reserve the space actually
# needed by numeric columns. Narrower tables keep an extra 50-twip cushion so
# Windows LibreOffice does not suppress a regression table whose numeric
# columns sit just under ~1120 twips; nine-column tables stay at the lower
# floor so the long identifier column is not starved.
_COMFORT_COLUMN_TWIPS = 850
_COMFORT_MAX_COLUMNS = 7
# 48+ character digests/identifiers stay unbroken at 7 pt; shorter identifiers
# (including a 45-character model label) keep 9 pt and fail honestly if they
# genuinely do not fit their fair share.
_COMPACT_LONG_TOKEN_CHARS = 48
_COMPACT_TOKEN_FONT_PT = 7.0
_TABLE_CAPTION_PREFIXES = ("表：", "表:", "图：", "图:", "Table:", "Figure:")


#: Ceiling of DejaVu Serif 9 pt glyph advances at 2048 units/em (180 twips/em).
#: Derived from the font's hmtx table; stored inline so rendering stays
#: deterministic on machines where the Linux fallback font is not installed.
_DEJAVU_SERIF_ADVANCE_TWIPS: dict[str, int] = {
    **dict.fromkeys("0123456789", 115),
    **dict.fromkeys("abcdefghijklmnopqrstuvwxyz", 116),
    "a": 108, "b": 116, "c": 101, "d": 116, "e": 107, "f": 67, "g": 116, "h": 116,
    "i": 58, "j": 56, "k": 110, "l": 58, "m": 171, "n": 116, "o": 109, "p": 116,
    "q": 116, "r": 86, "s": 93, "t": 73, "u": 116, "v": 102, "w": 155, "x": 102,
    "y": 102, "z": 95,
    **dict.fromkeys("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 185),
    "A": 130, "B": 133, "C": 138, "D": 145, "E": 132, "F": 125, "G": 144, "H": 157,
    "I": 72, "J": 73, "K": 135, "L": 120, "M": 185, "N": 158, "O": 148, "P": 122,
    "Q": 148, "R": 136, "S": 124, "T": 121, "U": 152, "V": 130, "W": 185, "X": 129,
    "Y": 119, "Z": 126,
    ".": 58, "_": 90, "-": 61, "−": 151, "+": 151, "%": 171, ":": 61, "/": 61,
    "—": 180, "–": 90, "(": 71, ")": 71,
}


def _token_advance_twips(token: str) -> int:
    # Unknown non-ASCII glyphs are conservatively wider than Latin lowercase.
    return sum(_DEJAVU_SERIF_ADVANCE_TWIPS.get(char, 125) for char in token)


def _estimated_token_width_twips(token: str) -> int:
    advance = _token_advance_twips(token)
    if len(token.lstrip("+-")) >= _COMPACT_LONG_TOKEN_CHARS:
        advance = (advance * 7 + 8) // 9
    return advance + _TABLE_CELL_PADDING_TWIPS


def _compact_long_token_runs(table: Any) -> int:
    count = 0
    for row in table.rows:
        for cell in row.cells:
            if not any(len(token.lstrip("+-")) >= _COMPACT_LONG_TOKEN_CHARS for token in unbreakable_tokens(cell.text)):
                continue
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(_COMPACT_TOKEN_FONT_PT)
            count += 1
    return count


_LATEX_RESIDUE_RE = re.compile(r"\\[A-Za-z]+")
_URL_PREFIXES = ("http://", "https://", "mailto:")
_HTML_TAG_RE = re.compile(r"^/?[a-zA-Z][a-zA-Z0-9-]*(\s[^<>]*)?/?$")
_EMAIL_AUTOLINK_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")

@contextmanager
def reference_docx_file(profile: str) -> Iterator[Path]:
    """Yield the packaged reference template for one audience profile."""

    if profile == "questionnaire":
        name = "reference-questionnaire.docx"
    elif profile in ("academic", "professional"):
        candidate = f"reference-{profile}.docx"
        name = candidate if resource_exists(f"assets/{candidate}") else "reference.docx"
    else:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--profile",
            reason="未知的文档画像：" + str(profile),
            fix=["使用 academic 或 professional"],
        )
    with resource_as_file(f"assets/{name}") as path:
        yield path


def _cm_to_twips(value: float) -> int:
    return int(round(value * TWIPS_PER_CM))


def _twips_to_cm(value: int) -> float:
    return round(value / TWIPS_PER_CM, 4)


def _empty_paragraph(text: str, style: str | None = None):
    return {"text": text, "style": style}


# ---------------------------------------------------------------------------
# Questionnaire rendering (python-docx)


def _clear_body(document: Document) -> None:
    body = document._element.body
    for child in list(body):
        if child.tag != qn("w:sectPr"):
            body.remove(child)


def _repeat_header(row) -> None:
    properties = row._tr.get_or_add_trPr()
    for existing in properties.findall(qn("w:tblHeader")):
        properties.remove(existing)
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    properties.append(repeat)


def _prevent_split(row) -> None:
    properties = row._tr.get_or_add_trPr()
    for existing in properties.findall(qn("w:cantSplit")):
        properties.remove(existing)
    cannot_split = OxmlElement("w:cantSplit")
    cannot_split.set(qn("w:val"), "true")
    properties.append(cannot_split)


def _set_child(parent, tag: str, **attributes: str):
    element = parent.find(qn(tag))
    if element is None:
        element = OxmlElement(tag)
        parent.append(element)
    for key, value in attributes.items():
        element.set(qn("w:" + key), value)
    return element


def _apply_table_structure(
    table,
    widths_twips: list[int],
    *,
    borders: bool = True,
    style_name: str | None = None,
) -> None:
    """Synchronise ``tblGrid``, ``tblW`` and every ``tcW`` with fixed layout."""

    if style_name:
        table.style = style_name
    table.autofit = False
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    total = sum(widths_twips)
    _set_child(tbl_pr, "w:tblW", w=str(total), type="dxa")
    _set_child(tbl_pr, "w:tblLayout", type="fixed")
    # Explicit, modest side padding keeps dense numeric/hash tables legible
    # under both Word fonts and LibreOffice's wider DejaVu Serif fallback.
    for existing in tbl_pr.findall(qn("w:tblCellMar")):
        tbl_pr.remove(existing)
    cell_margins = OxmlElement("w:tblCellMar")
    for edge in ("left", "right"):
        margin = OxmlElement(f"w:{edge}")
        margin.set(qn("w:w"), str(_TABLE_SIDE_MARGIN_TWIPS))
        margin.set(qn("w:type"), "dxa")
        cell_margins.append(margin)
    tbl_pr.append(cell_margins)
    if borders:
        for existing in tbl_pr.findall(qn("w:tblBorders")):
            tbl_pr.remove(existing)
        tbl_borders = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            element = OxmlElement(f"w:{edge}")
            element.set(qn("w:val"), "single")
            element.set(qn("w:sz"), "6")
            element.set(qn("w:space"), "0")
            element.set(qn("w:color"), TABLE_BORDER_COLOR)
            tbl_borders.append(element)
        tbl_pr.append(tbl_borders)

    grid = tbl.find(qn("w:tblGrid"))
    if grid is None:
        grid = OxmlElement("w:tblGrid")
        tbl.insert(list(tbl).index(tbl_pr) + 1, grid)
    for child in list(grid):
        grid.remove(child)
    for width in widths_twips:
        column = OxmlElement("w:gridCol")
        column.set(qn("w:w"), str(int(width)))
        grid.append(column)

    for row in table.rows:
        column_index = 0
        for tc in row._tr.tc_lst:
            span = int(getattr(tc, "grid_span", 1) or 1)
            width = sum(widths_twips[column_index : column_index + span])
            tc_pr = tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.insert(0, tc_w)
            tc_w.set(qn("w:w"), str(int(width)))
            tc_w.set(qn("w:type"), "dxa")
            column_index += span


def _keep_table_together(table) -> None:
    rows = list(table.rows)
    for row_index, row in enumerate(rows):
        _prevent_split(row)
        if row_index < len(rows) - 1:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True


def _option_label(item: dict[str, Any], value: Any) -> str:
    for option in item.get("options", []):
        if option["value"] == value:
            return option["label"]
    return str(value)


def questionnaire_variables(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten a confirmed questionnaire plan into dictionary rows."""

    validate_questionnaire_spec(spec)
    variables: list[dict[str, Any]] = []
    for section in spec["sections"]:
        for item in section["items"]:
            if item["response_type"] == "matrix":
                for row in item.get("matrix_rows", []):
                    variables.append(
                        {
                            "section_id": section["id"],
                            "item_id": item["id"],
                            "variable": row["variable"],
                            "label": row["label"],
                            "response_type": "likert",
                            "required": item["required"],
                            "options": item.get("options"),
                            "scale": item.get("scale"),
                            "construct": row.get("construct") or item.get("construct"),
                            "reverse_scored": item.get("reverse_scored", False),
                            "routing": item.get("routing", []),
                        }
                    )
            else:
                variables.append(
                    {
                        "section_id": section["id"],
                        "item_id": item["id"],
                        "variable": item["variable"],
                        "label": item["text"],
                        "response_type": item["response_type"],
                        "required": item["required"],
                        "options": item.get("options"),
                        "scale": item.get("scale"),
                        "construct": item.get("construct"),
                        "reverse_scored": item.get("reverse_scored", False),
                        "routing": item.get("routing", []),
                    }
                )
    return variables


def questionnaire_dictionary_csv(spec: dict[str, Any]) -> bytes:
    """Render the questionnaire data dictionary as UTF-8 CSV bytes."""

    fields = [
        "section_id",
        "item_id",
        "variable",
        "label",
        "response_type",
        "required",
        "values",
        "construct",
        "reverse_scored",
        "routing",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for item in questionnaire_variables(spec):
        if item["options"]:
            values = json.dumps(item["options"], ensure_ascii=False)
        elif item["scale"]:
            values = json.dumps(item["scale"], ensure_ascii=False)
        else:
            values = ""
        writer.writerow(
            {
                **{key: item.get(key) for key in fields},
                "values": values,
                "routing": json.dumps(item["routing"], ensure_ascii=False),
            }
        )
    for rule in spec.get("scoring", []):
        writer.writerow(
            {
                "section_id": "derived",
                "item_id": "derived",
                "variable": rule["variable"],
                "label": f"{rule['method']} of {', '.join(rule['source_variables'])}",
                "response_type": "derived_numeric",
                "required": False,
                "values": "",
                "construct": "",
                "reverse_scored": False,
                "routing": "",
            }
        )
    return buffer.getvalue().encode("utf-8")


def _scale_options(item: dict[str, Any]) -> list[dict[str, Any]]:
    options = item.get("options")
    if options:
        return list(options)
    scale = item["scale"]
    return [
        {
            "value": value,
            "label": (
                scale.get("minimum_label", str(value))
                if value == scale["minimum"]
                else scale.get("maximum_label", str(value))
                if value == scale["maximum"]
                else str(value)
            ),
        }
        for value in range(scale["minimum"], scale["maximum"] + 1)
    ]


def _add_choice_options(document: Document, item: dict[str, Any]) -> None:
    options = list(item["options"])
    for index, option in enumerate(options):
        paragraph = document.add_paragraph(style="Option")
        paragraph.paragraph_format.left_indent = Cm(0.6)
        if index < len(options) - 1:
            paragraph.paragraph_format.keep_with_next = True
        paragraph.add_run(f"\u2610 {option['label']}")


def _add_likert_options(document: Document, item: dict[str, Any]) -> None:
    options = _scale_options(item)
    table = document.add_table(rows=1, cols=len(options))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    width_cm = 15.5 / len(options)
    widths = [_cm_to_twips(width_cm) for _ in options]
    for cell, option in zip(table.rows[0].cells, options, strict=True):
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.widow_control = True
        paragraph.add_run(f"\u2610 {option['label']}")
    _apply_table_structure(table, widths, style_name="Table Grid")
    _keep_table_together(table)


def _add_matrix(document: Document, item: dict[str, Any]) -> None:
    options = _scale_options(item)
    table = document.add_table(rows=1, cols=len(options) + 1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    first_width = _cm_to_twips(MATRIX_FIRST_COLUMN_CM)
    remaining_total = _cm_to_twips(MATRIX_TOTAL_WIDTH_CM) - first_width
    option_width = remaining_total // len(options)
    widths = [first_width] + [option_width for _ in options]
    widths[-1] += _cm_to_twips(MATRIX_TOTAL_WIDTH_CM) - sum(widths)

    header = table.rows[0]
    header.cells[0].text = "项目"
    for cell, option in zip(header.cells[1:], options, strict=True):
        cell.text = option["label"]
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    _repeat_header(header)
    for row in item["matrix_rows"]:
        cells = table.add_row().cells
        cells[0].text = row["label"]
        for cell in cells[1:]:
            cell.text = "\u2610"
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for row in table.rows:
        for cell in row.cells:
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    _apply_table_structure(table, widths, style_name="Table Grid")
    _keep_table_together(table)


def _routing_text(item: dict[str, Any], rule: dict[str, Any]) -> str:
    operator = {"equals": "等于", "not_equals": "不等于", "in": "属于"}[rule["operator"]]
    value = rule["value"]
    if isinstance(value, list):
        rendered = "、".join(_option_label(item, entry) for entry in value)
    else:
        rendered = _option_label(item, value)
    action = "结束问卷" if rule["action"] == "end" else f"跳至 {rule['target_item_id']}"
    return f"若答案{operator}“{rendered}”，请{action}。"


def render_questionnaire_docx(
    spec: dict[str, Any], template: Path, output: Path
) -> dict[str, Any]:
    """Render a confirmed questionnaire plan into DOCX and a dictionary artifact."""

    validate_questionnaire_spec(spec)
    template = Path(template)
    if not template.is_file():
        raise MrpError(
            ErrorCode.RESOURCE_MISSING,
            object=str(template),
            reason="问卷 Word 参考模板不存在：" + str(template),
            fix=["重新安装包或检查 mrp.resources/assets/reference-questionnaire.docx"],
            next_command="mrp doctor",
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        )
    document = Document(template)
    _clear_body(document)
    document.add_heading(spec["title"], level=0)
    document.add_paragraph(f"版本：{spec['version']}")
    for paragraph in spec.get("introduction", []):
        document.add_paragraph(paragraph)

    expected_text = [spec["title"]]
    item_number = 0
    for section_index, section in enumerate(spec["sections"]):
        if section_index and section.get("page_break_before"):
            document.add_page_break()
        document.add_heading(section["title"], level=1)
        expected_text.append(section["title"])
        if section.get("description"):
            document.add_paragraph(section["description"])
        for item in section["items"]:
            item_number += 1
            required = "（必答）" if item["required"] else ""
            paragraph = document.add_paragraph(style="Question")
            paragraph.paragraph_format.keep_with_next = True
            paragraph.paragraph_format.keep_together = True
            paragraph.paragraph_format.widow_control = True
            paragraph.add_run(f"{item_number}. {item['text']}{required}")
            expected_text.append(item["text"])
            has_following_block = item.get("instructions") or item["response_type"] in {
                "single_choice",
                "multiple_choice",
                "likert",
                "matrix",
                "numeric",
                "text",
            }
            if item.get("instructions"):
                note = document.add_paragraph(item["instructions"], style="Routing Note")
                if has_following_block:
                    note.paragraph_format.keep_with_next = True
            response_type = item["response_type"]
            if response_type in {"single_choice", "multiple_choice"}:
                _add_choice_options(document, item)
                expected_text.extend(option["label"] for option in item["options"])
            elif response_type == "likert":
                _add_likert_options(document, item)
                expected_text.extend(option["label"] for option in _scale_options(item))
            elif response_type == "matrix":
                _add_matrix(document, item)
                expected_text.extend(row["label"] for row in item["matrix_rows"])
                expected_text.extend(option["label"] for option in _scale_options(item))
            elif response_type == "numeric":
                unit = item["numeric"].get("unit", "")
                document.add_paragraph(f"____________________ {unit}", style="Option")
            elif response_type == "text":
                for _ in range(3):
                    document.add_paragraph("________________________________________", style="Option")
            else:  # pragma: no cover - guarded by the shared validator
                raise MrpError(
                    ErrorCode.QUESTIONNAIRE_INVALID,
                    object=item.get("id", "questionnaire"),
                    reason=f"不支持的题型：{response_type}",
                    fix=["改用 shared validator 支持的题型后重新提交问卷计划"],
                )
            for rule in item.get("routing", []):
                document.add_paragraph(_routing_text(item, rule), style="Routing Note")

    for paragraph in spec.get("closing", []):
        document.add_paragraph(paragraph)
    properties = document.core_properties
    properties.title = spec["title"]
    properties.subject = "Questionnaire"
    properties.author = "market-research-pipeline"
    properties.keywords = "questionnaire, survey, market research"
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(output)
    return {
        "item_count": item_number,
        "variable_count": len(questionnaire_variables(spec)) + len(spec.get("scoring", [])),
        "expected_text": expected_text,
    }


def sampling_plan_markdown(plan: dict[str, Any], title: str) -> str:
    """Render a confirmed sampling plan as Markdown for DOCX conversion."""

    lines = [
        f"# {title}：抽样与现场实施方案",
        "",
        "## 目标总体与抽样框",
        "",
        f"- 目标总体：{plan['target_population']}",
        f"- 抽样框：{plan['sampling_frame']}",
        f"- 抽样方法：{plan['sampling_method']}",
        f"- 计划样本量：{plan['planned_sample_size']}",
        f"- 预计应答率：{plan['expected_response_rate']:.1%}",
        "",
    ]
    if plan.get("strata"):
        lines.extend(["## 分层与配置", ""])
        for stratum in plan["strata"]:
            lines.extend([f"### {stratum['variable']}", "", "| 类别 | 计划比例 |", "|---|---:|"])
            for allocation in stratum["allocations"]:
                lines.append(f"| {allocation['value']} | {allocation['proportion']:.1%} |")
            lines.append("")
    fieldwork = plan["fieldwork"]
    lines.extend(
        [
            "## 现场实施",
            "",
            f"- 实施方式：{fieldwork['mode']}",
            f"- 招募方式：{fieldwork['recruitment']}",
            "",
            "### 纳入条件",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in fieldwork["eligibility"])
    lines.extend(["", "### 质量控制", ""])
    lines.extend(f"- {item}" for item in fieldwork["quality_controls"])
    lines.extend(["", "### 隐私与数据保护", ""])
    lines.extend(f"- {item}" for item in fieldwork["privacy_controls"])
    lines.extend(["", "## 推断边界", "", plan["inference_scope"], ""])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Markdown source checks


def validate_markdown_source(
    text: str,
    source: Path,
    *,
    require_simulation_disclosure: bool = False,
    allowed_roots: Sequence[Path] | None = None,
) -> list[Path]:
    """Validate a generic Markdown source and return its local image paths.

    With Pandoc available this uses a sandboxed AST parse so inline images,
    reference-style images and active raw HTML cannot bypass validation. Local
    raster images must resolve (after percent-decoding and symlink resolution)
    inside ``allowed_roots``; when omitted only the source directory is allowed.
    """

    ensure_markdown_size(text, source)
    if not re.search(r"^#\s+\S+", text, flags=re.MULTILINE):
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=str(source),
            reason="文档源缺少一级标题（# 标题），无法生成 DOCX 标题结构",
            fix=["在 Markdown 第一行补充 # 标题 后重新运行 render"],
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    without_comments = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    prose_text = _FENCED_CODE_RE.sub(" ", without_comments)
    prose_text = _INLINE_CODE_RE.sub(" ", prose_text)
    prose_text = _MATH_SPAN_RE.sub(" ", prose_text)
    placeholders: list[str] = []
    for match in PLACEHOLDER_PATTERN.finditer(prose_text):
        token = match.group(0)
        if token.startswith("<"):
            inner = token[1:-1].strip()
            if (
                inner.lower().startswith(_URL_PREFIXES)
                or _HTML_TAG_RE.match(inner)
                or _EMAIL_AUTOLINK_RE.match(inner)
                or re.search(r"(?:\]\(\s*|\]:\s*)$", prose_text[: match.start()])
            ):
                continue
        placeholders.append(token)
    if placeholders:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=str(source),
            reason="文档源包含未解析的占位符：" + "、".join(placeholders[:5]),
            fix=["补齐 [TODO]/[TBD]/<占位> 内容后重新运行 render"],
            details={"placeholders": placeholders[:10]},
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    if require_simulation_disclosure and "模拟数据" not in text and "simulated data" not in text.lower():
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=str(source),
            reason="演练报告源必须显式披露模拟数据（模拟数据 / simulated data）",
            fix=["在报告源加入模拟演练声明，或重新运行 report compose 生成含声明的报告源"],
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    from mrp.engine.render import pandoc as pandoc_engine

    executable = pandoc_engine.find_pandoc()
    if executable is not None:
        document = pandoc_engine.parse_markdown_ast(executable, text, object_name=str(source))
        return sanitize_markdown_ast(document, source=Path(source), allowed_roots=allowed_roots)

    # Without Pandoc no conversion can start: require_pandoc() raises exit 6 in
    # the caller. This bounded fallback keeps the basic inline-image checks for
    # direct validation calls and never becomes the rendering path.
    fallback_images: list[Path] = []
    fallback_roots = (
        [root.resolve() for root in allowed_roots]
        if allowed_roots is not None
        else [Path(source).resolve().parent]
    )
    for raw in IMAGE_PATTERN.findall(without_comments):
        value = raw.strip().strip('"').split(" ", 1)[0]
        if value.lower().startswith(_URL_PREFIXES + ("data:", "file:")):
            raise MrpError(
                ErrorCode.RENDER_VALIDATION_FAILED,
                object=str(source),
                reason="文档源引用了远程图片，离线渲染不受支持：" + value,
                fix=["将图片下载到项目目录并在 Markdown 中使用相对路径引用"],
                exit_code=ExitCode.EXECUTION_FAILED,
            )
        path = Path(value)
        if not path.is_absolute():
            path = Path(source).resolve().parent / path
        path = path.resolve()
        if not any(path.is_relative_to(root) for root in fallback_roots):
            raise MrpError(
                ErrorCode.RENDER_VALIDATION_FAILED,
                object=str(source),
                reason="文档源引用的图片路径超出项目目录与文档源目录：" + value,
                fix=["将图片放入项目目录，并使用项目内相对路径引用"],
                details={"image": value},
                exit_code=ExitCode.EXECUTION_FAILED,
            )
        if not path.is_file():
            raise MrpError(
                ErrorCode.RENDER_VALIDATION_FAILED,
                object=str(source),
                reason="文档源引用的图片不存在：" + value,
                fix=["修正图片相对路径，或将图片放入项目目录后重试"],
                details={"image": value, "resolved": str(path)},
                exit_code=ExitCode.EXECUTION_FAILED,
            )
        fallback_images.append(path)
    return fallback_images


# ---------------------------------------------------------------------------
# DOCX layout repair and rehearsal marking


def _twips(length) -> int:
    return int(round(int(length) / 635)) if length is not None else 0


def _section_text_width_twips(document: Document) -> int:
    section = document.sections[0]
    width = _twips(section.page_width) or _cm_to_twips(21.0)
    left = _twips(section.left_margin) or _cm_to_twips(2.54)
    right = _twips(section.right_margin) or _cm_to_twips(2.54)
    return max(width - left - right, _cm_to_twips(8.0))


def _ensure_pandoc_styles(document: Any) -> int:
    """Define paragraph styles Pandoc references but its reference may omit.

    ``Compact`` is emitted for every pipe-table cell. A reference document
    without that definition renders with detached cell text in LibreOffice.
    The shipped templates now define it; this runtime fallback also protects
    documents rendered with an older template.
    """

    styles = document.styles
    added = 0
    if PANDOC_COMPACT_STYLE not in styles:
        compact = styles.add_style(PANDOC_COMPACT_STYLE, WD_STYLE_TYPE.PARAGRAPH)
        compact.base_style = styles["Normal"]
        compact.paragraph_format.space_before = 0
        compact.paragraph_format.space_after = 0
        compact.paragraph_format.widow_control = True
        added += 1
    defined = {
        str(node.get(qn("w:styleId")))
        for node in styles.element.findall(qn("w:style"))
        if node.get(qn("w:styleId"))
    }
    referenced = {
        str(node.get(qn("w:val")))
        for node in document.element.iter(qn("w:pStyle"))
        if node.get(qn("w:val"))
    }
    for style_id in sorted(referenced - defined):
        # Future Pandoc releases may introduce another paragraph style. Give
        # it a harmless Normal-based definition so validation can explain and
        # reject nothing silently; layout still has to pass its checks.
        style = styles.add_style(style_id, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = styles["Normal"]
        style.paragraph_format.widow_control = True
        added += 1
    return added


def _readable_column_widths(table: Any, available: int) -> list[int]:
    """Allocate auto table columns from the widest unbreakable token per column.

    Dates, signed decimals and model identifiers must not be split inside a
    word. CJK labels may wrap between characters. If all preferred widths do
    not fit, max-min fair allocation gives every short/numeric column its full
    need first and lets only the genuinely oversized columns share what is
    left. The algorithm is a single sort plus linear passes: it always
    terminates for any positive available width and column count.
    """

    column_count = len(table.columns)
    if column_count == 0:
        return []
    floor = _COMFORT_COLUMN_TWIPS if column_count <= _COMFORT_MAX_COLUMNS else _MIN_READABLE_COLUMN_TWIPS
    wanted = [floor] * column_count
    for row in table.rows:
        column_index = 0
        for tc in row._tr.tc_lst:
            span = max(1, int(tc.grid_span or 1))
            if column_index >= column_count:
                break
            text = "".join(node.text or "" for node in tc.iter(qn("w:t")))
            estimate = floor
            for token in unbreakable_tokens(text):
                estimate = max(estimate, _estimated_token_width_twips(token))
            covered = min(span, column_count - column_index)
            # A merged cell spans ``covered`` columns; distributing its need
            # across them guarantees the span is wide enough without counting
            # the same text once per covered column.
            per_column = (estimate + covered - 1) // covered
            for offset in range(covered):
                wanted[column_index + offset] = max(wanted[column_index + offset], per_column)
            column_index += covered
    if sum(wanted) <= available:
        widths = list(wanted)
        share, extra = divmod(available - sum(wanted), column_count)
        for index in range(column_count):
            widths[index] += share + (1 if index < extra else 0)
        return widths
    # Max-min fair water filling. Every column whose desired width is within
    # its fair share receives it in full; the remaining columns split the rest.
    widths = [0] * column_count
    remaining = available
    order = sorted(range(column_count), key=lambda index: (wanted[index], index))
    for position, index in enumerate(order):
        columns_left = column_count - position
        fair_share = remaining // columns_left
        if wanted[index] <= fair_share:
            widths[index] = wanted[index]
            remaining -= wanted[index]
            continue
        share, extra = divmod(remaining, columns_left)
        for offset, other in enumerate(order[position:]):
            widths[other] = share + (1 if offset < extra else 0)
        break
    return widths


def finalize_docx_layout(path: Path, *, auto_fit: bool = True) -> dict[str, Any]:
    """Repair template styles, table layout and heading/caption pagination.

    Pandoc assigns the ``Table`` style to pipe tables but may emit zero-width
    grid columns or equal-width columns that split model identifiers and
    dates mid-word. This pass defines missing compatibility styles, gives
    auto-layout tables width from their unbreakable tokens and keeps each row,
    table caption and heading with its following content. Deliberate explicit
    widths (for example the 7 cm matrix first column) are preserved. It is
    idempotent and returns summary metrics.
    """

    document = Document(str(path))
    available = _section_text_width_twips(document)
    added_styles = _ensure_pandoc_styles(document)
    repaired_tables = 0
    protected_rows = 0
    compact_long_token_cells = 0
    for table in document.tables:
        column_count = len(table.columns)
        if column_count == 0:
            continue
        grid = table._tbl.find(qn("w:tblGrid"))
        raw_widths: list[int] = []
        if grid is not None:
            for col in grid.findall(qn("w:gridCol")):
                try:
                    raw_widths.append(int(float(col.get(qn("w:w")) or 0)))
                except ValueError:
                    raw_widths.append(0)
        raw_widths_valid = len(raw_widths) == column_count and all(width > 0 for width in raw_widths)
        if auto_fit:
            # Pandoc's automatic pipe-table grid is derived from text length
            # and is not a deliberate presentation choice; fit it from the
            # actual unbreakable tokens. The questionnaire path passes
            # auto_fit=False so its explicit matrix geometry is preserved.
            widths = _readable_column_widths(table, available)
        elif not raw_widths_valid:
            width = available // column_count
            widths = [width] * column_count
            widths[-1] += available - sum(widths)
        else:
            total = sum(raw_widths)
            if total > available * 1.05 or total < available * 0.5:
                widths = [max(1, int(round(item * available / total))) for item in raw_widths]
                widths[-1] += available - sum(widths)
            else:
                # Deliberate widths (for example the 7 cm matrix first column)
                # are preserved as long as they fit the text block.
                widths = list(raw_widths)
        try:
            style_name = "Table Grid" if table.style is not None and table.style.name == "Table Grid" else "Table"
            _apply_table_structure(table, widths, borders=True, style_name=style_name)
        except KeyError:
            _apply_table_structure(table, widths, borders=True, style_name=None)
        compact_long_token_cells += _compact_long_token_runs(table)
        for row in table.rows:
            _prevent_split(row)
            protected_rows += 1
        repaired_tables += 1

    heading_count = 0
    caption_count = 0
    for paragraph in document.paragraphs:
        style_name = paragraph.style.name if paragraph.style is not None else ""
        text = paragraph.text.strip()
        if style_name == "Title" or style_name.startswith("Heading"):
            heading_count += 1
            paragraph.paragraph_format.keep_with_next = True
            paragraph.paragraph_format.keep_together = True
            paragraph.paragraph_format.widow_control = True
        elif style_name in ("Caption", "Table Caption") or text.startswith(_TABLE_CAPTION_PREFIXES):
            caption_count += 1
            paragraph.paragraph_format.keep_with_next = True
            paragraph.paragraph_format.keep_together = True
    document.save(str(path))
    return {
        "repaired_tables": repaired_tables,
        "protected_rows": protected_rows,
        "compact_long_token_cells": compact_long_token_cells,
        "captions": caption_count,
        "compatibility_styles_added": added_styles,
        "headings": heading_count,
        "text_width_twips": available,
    }


def mark_rehearsal(path: Path) -> None:
    """Mark a rehearsal DOCX on the first page, every header and core properties."""

    document = Document(str(path))
    for section in document.sections:
        header = section.header
        paragraph = header.paragraphs[0] if header.paragraphs else header.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if SIMULATION_MARKER not in paragraph.text:
            run = paragraph.add_run(SIMULATION_MARKER)
            run.bold = True
            run.font.color.rgb = RGBColor(192, 0, 0)
    if document.paragraphs:
        notice = document.paragraphs[0].insert_paragraph_before()
    else:  # pragma: no cover - a rendered document always has paragraphs
        notice = document.add_paragraph()
    notice.alignment = WD_ALIGN_PARAGRAPH.CENTER
    notice.paragraph_format.keep_with_next = True
    run = notice.add_run(
        f"{SIMULATION_MARKER}：本文件仅用于流程验证、教学或方法预演，不代表真实调查结果。"
    )
    run.bold = True
    run.font.color.rgb = RGBColor(192, 0, 0)
    document.core_properties.subject = "Simulated-data pipeline rehearsal"
    document.core_properties.keywords = "simulated data, rehearsal, not real evidence"
    document.save(str(path))


# ---------------------------------------------------------------------------
# Structural DOCX validation


def _xml_text(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    return "".join(node.text or "" for node in root.iter(f"{{{WORD_NAMESPACE}}}t"))


def _validation_failure(
    path: Path,
    reason: str,
    *,
    fix: list[str] | None = None,
    details: dict[str, Any] | None = None,
    object_name: str | None = None,
) -> MrpError:
    return MrpError(
        ErrorCode.RENDER_VALIDATION_FAILED,
        object=object_name or str(path),
        reason=reason,
        fix=fix
        or [
            "检查文档源、公式与参考模板后重新运行 render；失败的渲染不会登记为交付物",
            "运行 mrp doctor 检查 Pandoc 与模板完整性",
        ],
        details={"path": str(path), **(details or {})},
        exit_code=ExitCode.EXECUTION_FAILED,
    )


def validate_docx(
    path: Path,
    *,
    expected_images: int = 0,
    expected_math: int | None = None,
    expected_text: list[str] | None = None,
    required_marker: str | None = None,
    latex_tokens: set[str] | None = None,
    expected_tables: int | None = None,
    object_name: str | None = None,
) -> dict[str, Any]:
    """Validate the produced DOCX package and return its structural metrics."""

    target = Path(path)
    if not target.is_file() or target.stat().st_size < 1024:
        raise _validation_failure(
            target,
            "DOCX 缺失或文件异常过小，无法作为有效交付物",
            details={"exists": target.is_file(), "size": target.stat().st_size if target.is_file() else 0},
            object_name=object_name,
        )
    if target.stat().st_size > MAX_DOCX_BYTES:
        raise _validation_failure(
            target,
            f"DOCX 文件超过资源上限：{target.stat().st_size} 字节，上限 {MAX_DOCX_BYTES} 字节",
            details={"size": target.stat().st_size, "limit": MAX_DOCX_BYTES},
            object_name=object_name,
        )
    try:
        with zipfile.ZipFile(target) as archive:
            names = set(archive.namelist())
            missing = {"[Content_Types].xml", "word/document.xml"} - names
            if missing:
                raise _validation_failure(
                    target,
                    "DOCX 缺少必要部件：" + "、".join(sorted(missing)),
                    details={"missing_parts": sorted(missing)},
                    object_name=object_name,
                )
            package_violations = zip_package_violations(archive, archive.namelist())
            if package_violations:
                raise _validation_failure(
                    target,
                    "DOCX 包结构不安全或超过资源上限：" + package_violations[0],
                    details={"package_violations": package_violations[:10]},
                    object_name=object_name,
                )
            relationship_violations = docx_relationship_violations(archive, archive.namelist())
            if relationship_violations:
                raise _validation_failure(
                    target,
                    "DOCX 包含不安全的外部关系或图片引用：" + relationship_violations[0],
                    details={"relationship_violations": relationship_violations[:10]},
                    object_name=object_name,
                )
            media = [name for name in names if name.startswith("word/media/")]
            document_xml = archive.read("word/document.xml")
            header_xml = [
                archive.read(name) for name in names if re.fullmatch(r"word/header\d+\.xml", name)
            ]
            footer_xml = [
                archive.read(name) for name in names if re.fullmatch(r"word/footer\d+\.xml", name)
            ]
            styles_xml = archive.read("word/styles.xml") if "word/styles.xml" in names else b""
            core_xml = archive.read("docProps/core.xml") if "docProps/core.xml" in names else b""
    except zipfile.BadZipFile as exc:
        raise _validation_failure(target, f"DOCX 不是合法的 ZIP/OOXML 容器：{exc}", object_name=object_name) from exc

    root = ET.fromstring(document_xml)
    math_count = len(root.findall(f".//{{{MATH_NAMESPACE}}}oMath"))
    if expected_math is not None and math_count != expected_math:
        raise _validation_failure(
            target,
            f"DOCX 原生 Word 公式数量不符：期望 {expected_math}，实际 {math_count}（可能存在未转换的 LaTeX）",
            details={"expected_math": expected_math, "actual_math": math_count},
            object_name=object_name,
        )
    if expected_images and len(media) < expected_images:
        raise _validation_failure(
            target,
            f"DOCX 图片数量不足：期望至少 {expected_images}，实际 {len(media)}",
            details={"expected_images": expected_images, "actual_images": len(media)},
            object_name=object_name,
        )
    table_count = len(root.findall(f".//{{{WORD_NAMESPACE}}}tbl"))
    if expected_tables is not None and table_count < expected_tables:
        raise _validation_failure(
            target,
            f"DOCX 表格退化为文本或丢失：期望至少 {expected_tables} 个表格，实际 {table_count}",
            details={"expected_tables": expected_tables, "actual_tables": table_count},
            object_name=object_name,
        )

    defined_styles: set[str] = set()
    if styles_xml:
        styles_root = ET.fromstring(styles_xml)
        defined_styles = {
            str(node.get(f"{{{WORD_NAMESPACE}}}styleId"))
            for node in styles_root.findall(f"{{{WORD_NAMESPACE}}}style")
            if node.get(f"{{{WORD_NAMESPACE}}}styleId")
        }
    referenced_styles: set[str] = set()
    for tag in ("pStyle", "tblStyle"):
        for node in root.findall(f".//{{{WORD_NAMESPACE}}}{tag}"):
            value = node.get(f"{{{WORD_NAMESPACE}}}val")
            if value:
                referenced_styles.add(str(value))
    undefined_styles = sorted(referenced_styles - defined_styles)
    if undefined_styles:
        raise _validation_failure(
            target,
            "DOCX 引用了未定义的样式：" + "、".join(undefined_styles),
            fix=["更新内置参考模板或重新运行 render，使所有被引用样式具有定义后逐页验收"],
            details={"undefined_styles": undefined_styles},
            object_name=object_name,
        )

    visible_text = _xml_text(document_xml)
    header_text = "".join(_xml_text(value) for value in header_xml)
    missing_text = [value for value in expected_text or [] if value not in visible_text]
    if missing_text:
        raise _validation_failure(
            target,
            "DOCX 缺少预期可见文本：" + "、".join(missing_text[:5]),
            details={"missing_text": missing_text[:10]},
            object_name=object_name,
        )
    if required_marker:
        if required_marker not in visible_text:
            raise _validation_failure(
                target,
                "演练文档正文缺少模拟数据演练标记",
                details={"required_marker": required_marker, "where": "body"},
                object_name=object_name,
            )
        if required_marker not in header_text:
            raise _validation_failure(
                target,
                "演练文档页眉缺少持续显示的模拟数据演练标记",
                details={"required_marker": required_marker, "where": "header"},
                object_name=object_name,
            )

    residues = sorted(token for token in (latex_tokens or set()) if token in visible_text)
    generic = sorted(set(_LATEX_RESIDUE_RE.findall(visible_text)))
    for token in generic:
        if token not in residues:
            residues.append(token)
    if residues:
        raise _validation_failure(
            target,
            "DOCX 正文残留未渲染的 LaTeX 控制序列：" + "、".join(residues[:6]),
            fix=["检查公式是否全部转为原生 OMML；移除不支持的宏或原始 TeX 后重新渲染"],
            details={"latex_residues": residues[:10]},
            object_name=object_name,
        )

    # InstrText may also contain PAGE fields; only TOC instructions count here.
    instr_texts = [node.text or "" for node in root.iter(f"{{{WORD_NAMESPACE}}}instrText")]
    toc_field = any(re.search(r"\bTOC\b", value, flags=re.IGNORECASE) for value in instr_texts)
    core_text = core_xml.decode("utf-8", errors="ignore")
    rehearsal_marked = (
        "Simulated-data pipeline rehearsal" in core_text
        and "simulated data, rehearsal, not real evidence" in core_text
    )
    if required_marker and not rehearsal_marked:
        raise _validation_failure(
            target,
            "演练 DOCX 的 core properties 未标记模拟数据（subject/keywords）",
            details={"rehearsal_marked": rehearsal_marked},
            object_name=object_name,
        )

    return {
        "size": target.stat().st_size,
        "media_count": len(media),
        "math_count": math_count,
        "table_count": table_count,
        "text_characters": len(visible_text),
        "header_characters": len(header_text),
        "document_xml_bytes": len(document_xml),
        "toc_field": toc_field,
        "rehearsal_marked": rehearsal_marked,
        "has_styles": len(styles_xml) > 0,
        "defined_styles": len(defined_styles),
        "undefined_styles": undefined_styles,
        "has_footer": bool(footer_xml),
    }
