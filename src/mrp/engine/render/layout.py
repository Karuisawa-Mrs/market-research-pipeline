"""Page-level DOCX layout acceptance (design section 7.5).

The target DOCX is converted to PDF by LibreOffice headless in an isolated
temporary user profile, then rendered and analysed page by page with PyMuPDF.
The resulting ``layout_report`` binds the DOCX SHA-256 and both tool versions.
Missing LibreOffice/PyMuPDF is ``DEPENDENCY_MISSING`` (exit 6); a document that
renders but violates a layout rule is ``LAYOUT_CHECK_FAILED`` (exit 5).
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.engine.render.docx import SIMULATION_MARKER, TWIPS_PER_CM
from mrp.engine.render.safety import (
    MAX_DOCX_BYTES,
    OutputLimitExceeded,
    isolated_environment,
    run_bounded_process,
)
from mrp.engine.render.tokens import unbreakable_tokens

WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{WORD_NAMESPACE}}}"
_VALID_BORDER_VALUES = {
    "single",
    "thick",
    "double",
    "dotted",
    "dashed",
    "dotdash",
    "dotdotdash",
    "doublewave",
    "wave",
    "triple",
    "thinThickSmallGap",
    "thickThinSmallGap",
    "thinThickMediumGap",
    "thickThinMediumGap",
    "thinThickLargeGap",
    "thickThinLargeGap",
    "thickThickSmallGap",
    "thickThickThinSmallGap",
    "thickThinThickSmallGap",
    "thinThickThickSmallGap",
    "thickThinThickMediumGap",
    "thinThickThickMediumGap",
    "thickThinThickLargeGap",
    "thinThickThickLargeGap",
    "threeDEmboss",
    "threeDEngrave",
    "outset",
    "inset",
}
_PLACEHOLDER_TERMS = (
    "[TODO]",
    "[TBD]",
    "待补充",
    "待填写",
    "待定",
    "此处",
    "执行后引用",
    "XXX",
)
_MATH_FONT_HINTS = ("OpenSymbol", "CambriaMath", "Cambria Math", "STIX", "DejaVuMath", "LiberationSerif-Italic")
_MATH_CHARS = set("∑∫√±×÷≤≥≠≈∞∈∂∇αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ´^_")



def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _twips_to_cm(width: int) -> float:
    return round(width / TWIPS_PER_CM, 3)


# ---------------------------------------------------------------------------
# Dependency discovery


def _libreoffice_candidates() -> list[str]:
    candidates: list[str] = []
    for env_var in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_var)
        if base:
            candidates.append(str(Path(base) / "LibreOffice" / "program" / "soffice.exe"))
    candidates.extend(
        [
            "/Applications/LibreOffice.app/Contents/MacOS/soffice",
            "/usr/bin/libreoffice",
            "/usr/bin/soffice",
            "/usr/lib/libreoffice/program/soffice",
        ]
    )
    return candidates


def find_soffice() -> str | None:
    """Locate LibreOffice without raising."""

    configured = os.environ.get("MRP_SOFFICE")
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
        located = shutil.which(configured)
        if located:
            return located
    for name in ("soffice", "libreoffice"):
        located = shutil.which(name)
        if located:
            return located
    for candidate in _libreoffice_candidates():
        path = Path(candidate)
        if path.is_file():
            return str(path)
    return None


def find_pymupdf_module() -> Any | None:
    """Import PyMuPDF (``fitz``) or return None when it is unavailable."""

    for name in ("fitz", "pymupdf"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    return None


def pymupdf_version(module: Any) -> str:
    version = getattr(module, "VersionBind", None)
    if version:
        return str(version)
    version = getattr(module, "version", None)
    if isinstance(version, tuple) and version:
        return str(version[0])
    return "PyMuPDF (version unknown)"


def require_layout_dependencies() -> tuple[str, Any]:
    """Return ``(soffice_path, fitz_module)`` or raise exit 6 with field actions."""

    soffice = find_soffice()
    if soffice is None:
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object="libreoffice",
            reason="未找到 LibreOffice，无法把 DOCX 转为 PDF 做逐页渲染验收；草稿仍可生成与查看，但不能通过 release 门",
            fix=[
                "安装 LibreOffice 并确保 soffice 在 PATH 中",
                "或设置环境变量 MRP_SOFFICE 指向 soffice 可执行文件",
                "安装后运行 mrp doctor 复查，再重新运行 mrp layout-check",
            ],
            next_command="mrp doctor",
            details={"dependency": "libreoffice", "env_var": "MRP_SOFFICE"},
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        )
    module = find_pymupdf_module()
    if module is None:
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object="pymupdf",
            reason="未安装 PyMuPDF，无法逐页渲染和分析 PDF；草稿仍可生成与查看，但不能通过 release 门",
            fix=[
                "运行 python -m pip install PyMuPDF",
                "安装后运行 mrp doctor 复查，再重新运行 mrp layout-check",
            ],
            next_command="mrp doctor",
            details={"dependency": "pymupdf"},
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        )
    return soffice, module


def _libreoffice_version(soffice: str) -> str:
    candidates = [soffice]
    if soffice.lower().endswith(".exe"):
        console = Path(soffice).with_suffix(".com")
        if console.is_file():
            candidates.insert(0, str(console))
    for candidate in candidates:
        try:
            completed = subprocess.run(
                [candidate, "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        first = (completed.stdout or completed.stderr or "").strip().splitlines()
        if first and "LibreOffice" in first[0]:
            return first[0].strip()
    return "LibreOffice (version unavailable)"


# ---------------------------------------------------------------------------
# DOCX package inspection


def _borders_are_visible(borders: Any) -> bool:
    if borders is None:
        return False
    found: dict[str, str] = {}
    for child in borders:
        local = child.tag.rsplit("}", 1)[-1]
        found[local] = str(child.get(_W + "val") or "").strip()
    required = ("top", "left", "bottom", "right", "insideH", "insideV")
    for edge in required:
        value = found.get(edge, "")
        if value.lower() in ("", "nil", "none"):
            return False
        if value not in _VALID_BORDER_VALUES:
            return False
    return True


def _style_has_visible_borders(style_id: str, styles: Mapping[str, Any]) -> bool:
    current = style_id
    seen: set[str] = set()
    while current and current not in seen:
        seen.add(current)
        element = styles.get(current)
        if element is None:
            return False
        tbl_pr = element.find(_W + "tblPr")
        if tbl_pr is not None and _borders_are_visible(tbl_pr.find(_W + "tblBorders")):
            return True
        based_on = element.find(_W + "basedOn")
        current = based_on.get(_W + "val") if based_on is not None else ""
    return False


def inspect_docx_structure(path: Path) -> dict[str, Any]:
    """Inspect styles, tables, grids, cell widths, headings and fields."""

    with zipfile.ZipFile(Path(path)) as archive:
        document_xml = archive.read("word/document.xml")
        styles_xml = archive.read("word/styles.xml") if "word/styles.xml" in archive.namelist() else b"<w:styles xmlns:w=\"%s\"/>" % WORD_NAMESPACE.encode()
    root = ET.fromstring(document_xml)
    styles_root = ET.fromstring(styles_xml)
    styles: dict[str, Any] = {}
    style_names: dict[str, str] = {}
    for style in styles_root.findall(_W + "style"):
        style_id = style.get(_W + "styleId") or ""
        styles[style_id] = style
        name_element = style.find(_W + "name")
        style_names[style_id] = (name_element.get(_W + "val") if name_element is not None else "") or style_id

    tables: list[dict[str, Any]] = []
    expected_cells = 0
    for table in root.iter(_W + "tbl"):
        tbl_pr = table.find(_W + "tblPr")
        style_element = tbl_pr.find(_W + "tblStyle") if tbl_pr is not None else None
        style_id = (style_element.get(_W + "val") if style_element is not None else "") or ""
        direct_borders = tbl_pr.find(_W + "tblBorders") if tbl_pr is not None else None
        border_ok = _borders_are_visible(direct_borders) or _style_has_visible_borders(style_id, styles)
        grid_element = table.find(_W + "tblGrid")
        grid = [
            int(float(col.get(_W + "w") or 0))
            for col in (grid_element.findall(_W + "gridCol") if grid_element is not None else [])
        ]
        rows = table.findall(_W + "tr")
        widths_ok = bool(grid) and all(width > 0 for width in grid)
        for row in rows:
            column_index = 0
            for cell in row.findall(_W + "tc"):
                tc_pr = cell.find(_W + "tcPr")
                span_element = tc_pr.find(_W + "gridSpan") if tc_pr is not None else None
                span = int(span_element.get(_W + "val") or 1) if span_element is not None else 1
                tc_w = tc_pr.find(_W + "tcW") if tc_pr is not None else None
                value = int(float(tc_w.get(_W + "w") or 0)) if tc_w is not None else 0
                width_type = (tc_w.get(_W + "type") if tc_w is not None else "") or ""
                expected = sum(grid[column_index : column_index + span]) if grid else 0
                if width_type != "dxa" or value != expected or expected <= 0:
                    widths_ok = False
                column_index += span
            if column_index != len(grid):
                widths_ok = False
        first_cell = "".join(node.text or "" for node in (rows[0].find(_W + "tc").iter(_W + "t")) ) if rows and rows[0].find(_W + "tc") is not None else ""
        token_counts: Counter[str] = Counter()
        for cell in table.iter(_W + "tc"):
            cell_text = "".join(node.text or "" for node in cell.iter(_W + "t"))
            token_counts.update(unbreakable_tokens(cell_text))
        tables.append(
            {
                "style_id": style_id,
                "style_name": style_names.get(style_id, style_id),
                "style_exists": style_id in styles,
                "borders_visible": border_ok,
                "grid_twips": grid,
                "grid_cm": [_twips_to_cm(width) for width in grid],
                "widths_consistent": widths_ok,
                "rows": len(rows),
                "columns": len(grid),
                "first_cell": first_cell,
                "tokens": sorted(token_counts),
                "token_counts": dict(sorted(token_counts.items())),
            }
        )
        expected_cells += len(rows) * len(grid)

    headings: list[dict[str, Any]] = []
    for paragraph in root.findall(f".//{_W}body/{_W}p"):
        p_pr = paragraph.find(_W + "pPr")
        p_style = p_pr.find(_W + "pStyle") if p_pr is not None else None
        style_id = (p_style.get(_W + "val") if p_style is not None else "") or ""
        style_name = style_names.get(style_id, style_id)
        match = re.match(r"(?i)^heading\s*([1-9])$", style_name.replace("heading", "Heading")) or re.match(r"(?i)^Heading([1-9])$", style_id)
        if match:
            text = "".join(node.text or "" for node in paragraph.iter(_W + "t"))
            if text.strip():
                headings.append({"level": int(match.group(1)), "text": text})

    instr_texts = [node.text or "" for node in root.iter(_W + "instrText")]
    simple_fields = [node.get(_W + "instr") or "" for node in root.iter(_W + "fldSimple")]
    toc_field = any(re.search(r"\bTOC\b", value, flags=re.IGNORECASE) for value in [*instr_texts, *simple_fields])
    return {
        "tables": tables,
        "table_count": len(tables),
        "expected_table_cells": expected_cells,
        "headings": headings,
        "toc_field": toc_field,
    }


# ---------------------------------------------------------------------------
# PDF conversion and analysis


def convert_docx_to_pdf(soffice: str, docx_path: Path) -> tuple[Path, tempfile.TemporaryDirectory[str]]:
    """Convert a validated DOCX with an isolated LibreOffice profile, cwd and env.

    LibreOffice has no portable offline sandbox; the caller's package
    validation is the boundary that rejects external relationships and active
    parts before the staged copy is handed to LibreOffice.
    """

    source = Path(docx_path).resolve()
    workdir = tempfile.TemporaryDirectory(prefix="mrp-layout-")
    base = Path(workdir.name)
    profile = base / "lo-profile"
    output_dir = base / "pdf"
    if source.stat().st_size > MAX_DOCX_BYTES:
        workdir.cleanup()
        raise MrpError(
            ErrorCode.LAYOUT_CHECK_FAILED,
            object=str(docx_path),
            reason=f"待验收 DOCX 超过资源上限：上限 {MAX_DOCX_BYTES} 字节",
            fix=["缩小文档或图片体积后重新运行 render 与 layout-check"],
            exit_code=ExitCode.ACCEPTANCE_FAILED,
        )
    profile.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    staged_input = base / (source.stem + ".docx")
    shutil.copyfile(source, staged_input)
    env = isolated_environment(base, extra_keys=("USERNAME", "SESSIONNAME"))
    if os.name != "nt":
        env["SAL_USE_VCLPLUGIN"] = "svp"
    env["SAL_DISABLE_OPENCL"] = "1"
    command = [
        soffice,
        "--headless",
        "--invisible",
        "--nologo",
        "--norestore",
        "--nolockcheck",
        "--nodefault",
        "--nofirststartwizard",
        f"-env:UserInstallation={profile.as_uri()}",
        "--convert-to",
        "pdf:writer_pdf_Export",
        "--outdir",
        str(output_dir),
        str(staged_input),
    ]
    try:
        completed = run_bounded_process(
            command,
            timeout=180,
            cwd=base,
            env=env,
            max_stdout=1024 * 1024,
            max_stderr=1024 * 1024,
        )
    except FileNotFoundError as exc:
        workdir.cleanup()
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object=str(soffice),
            reason=f"LibreOffice 可执行文件无法启动：{soffice}",
            fix=["安装 LibreOffice 或设置 MRP_SOFFICE 指向有效可执行文件", "运行 mrp doctor 复查"],
            next_command="mrp doctor",
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        ) from exc
    except (subprocess.TimeoutExpired, OutputLimitExceeded) as exc:
        workdir.cleanup()
        detail = (
            "LibreOffice 转 PDF 超时（180 秒），无法完成逐页验收"
            if isinstance(exc, subprocess.TimeoutExpired)
            else f"LibreOffice 输出超过资源上限（{exc.limit} 字节），无法完成逐页验收"
        )
        raise MrpError(
            ErrorCode.LAYOUT_CHECK_FAILED,
            object=str(docx_path),
            reason=detail,
            fix=["确认没有残留的 LibreOffice 进程占用文档后重试", "检查文档是否异常庞大"],
            exit_code=ExitCode.ACCEPTANCE_FAILED,
        ) from exc
    expected_pdf = output_dir / (source.stem + ".pdf")
    if completed.returncode != 0 or not expected_pdf.is_file() or expected_pdf.stat().st_size == 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:400]
        workdir.cleanup()
        raise MrpError(
            ErrorCode.LAYOUT_CHECK_FAILED,
            object=str(docx_path),
            reason=f"LibreOffice 未能把 DOCX 转为 PDF（退出码 {completed.returncode}）：{detail or '未生成 PDF'}",
            fix=["确认 DOCX 可被 LibreOffice 打开且未损坏", "重新运行 render 后再运行 layout-check"],
            details={"returncode": completed.returncode, "stderr": detail},
            exit_code=ExitCode.ACCEPTANCE_FAILED,
        )
    return expected_pdf, workdir


def _drawing_segments(drawings: Iterable[Mapping[str, Any]]) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    horizontal: list[tuple[float, float, float]] = []
    vertical: list[tuple[float, float, float]] = []
    for drawing in drawings:
        for item in drawing.get("items", []):
            kind = item[0]
            if kind == "l" and len(item) >= 3:
                p1, p2 = item[1], item[2]
                dx = abs(float(p2.x) - float(p1.x))
                dy = abs(float(p2.y) - float(p1.y))
                if dy <= 0.8 and dx >= 6:
                    horizontal.append(((float(p1.y) + float(p2.y)) / 2, min(float(p1.x), float(p2.x)), max(float(p1.x), float(p2.x))))
                elif dx <= 0.8 and dy >= 6:
                    vertical.append(((float(p1.x) + float(p2.x)) / 2, min(float(p1.y), float(p2.y)), max(float(p1.y), float(p2.y))))
    return horizontal, vertical


def _estimate_table_cells(horizontal: list[tuple[float, float, float]], vertical: list[tuple[float, float, float]]) -> int:
    if not horizontal or not vertical:
        return 0
    ys: list[float] = []
    for y, _, _ in sorted(horizontal):
        if not ys or abs(y - ys[-1]) > 1.2:
            ys.append(y)
    cells = 0
    for low, high in zip(ys, ys[1:], strict=False):
        if high - low <= 2:
            continue
        mid = (low + high) / 2
        active_x = sorted({round(x, 1) for x, y0, y1 in vertical if y0 - 1.0 <= mid <= y1 + 1.0})
        if len(active_x) >= 2:
            cells += len(active_x) - 1
    return cells


def _is_page_furniture(text: str) -> bool:
    compact = re.sub(r"\s+", " ", text).strip()
    return bool(
        re.fullmatch(r"(?:第\s*)?\d+(?:\s*(?:页|/\s*\d+|of\s+\d+))?", compact, re.IGNORECASE)
    )


def _page_record(page: Any, number: int) -> dict[str, Any]:
    width, height = float(page.rect.width), float(page.rect.height)
    blocks = [block for block in page.get_text("blocks", sort=True) if len(block) >= 5]
    # Keep genuine body text low on the page (for example a one-line answer
    # following a subheading in Linux LibreOffice, whose baseline can descend
    # below 90% of page height). Exclude page-number furniture explicitly;
    # headers above the top margin remain excluded geometrically.
    body_blocks = [
        block
        for block in blocks
        if float(block[3]) <= height * 0.965
        and float(block[1]) >= height * 0.035
        and str(block[4]).strip()
        and not _is_page_furniture(str(block[4]))
    ]
    body_text = "\n".join(str(block[4]).strip() for block in body_blocks)
    images = page.get_images(full=True)
    meaningful = bool(re.search(r"[0-9A-Za-z\u3400-\u9fff\u0370-\u03ff]", body_text))
    drawings = page.get_drawings()
    horizontal, vertical = _drawing_segments(drawings)
    sorted_text = page.get_text("text", sort=True) or ""
    fonts = [str(item[3]) for item in page.get_fonts()]
    public = {
        "number": number,
        "width": round(width, 2),
        "height": round(height, 2),
        "blank": not meaningful and not images,
        "table_cells": _estimate_table_cells(horizontal, vertical),
        "text_blocks": len(body_blocks),
    }
    return {
        "public": public,
        "body_text": body_text,
        "sorted_text": sorted_text,
        "body_blocks": body_blocks,
        "fonts": fonts,
        "horizontal": horizontal,
        "vertical": vertical,
    }


def _check(check_id: str, ok: bool, detail: str, *, page: int | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"id": check_id, "ok": bool(ok), "detail": detail}
    if page is not None:
        payload["page"] = page
    return payload


def _toc_check(docx_info: Mapping[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    headings = [item["text"] for item in docx_info.get("headings") or []]
    subheadings = [_compact(item) for item in headings if _compact(item) not in {"", "目录", "目錄"}] 
    page_lines = [line.strip() for record in records for line in record["sorted_text"].splitlines() if line.strip()]
    compact_lines = [_compact(line) for line in page_lines]
    toc_positions = [index for index, line in enumerate(compact_lines) if line in {"目录", "目錄", "contents", "tableofcontents"}]
    has_field = bool(docx_info.get("toc_field"))
    if not toc_positions and not has_field:
        return _check("no_empty_toc", True, "未生成目录（短文档默认不强制目录）")
    if not toc_positions and has_field:
        return _check("no_empty_toc", False, "DOCX 含 TOC 域但渲染结果没有可见目录条目（填空目录）")
    position = toc_positions[0]
    tail = compact_lines[position + 1 :]
    entries = [heading for heading in subheadings if any(heading and heading in line for line in tail)]
    if not entries:
        return _check("no_empty_toc", False, "检测到目录标题但其后没有任何目录条目（空白目录）")
    return _check("no_empty_toc", True, f"目录已生成且含 {len(entries)} 个可读条目")


def _orphan_check(docx_info: Mapping[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    heading_texts = {
        _compact(item["text"])
        for item in docx_info.get("headings") or []
        if _compact(item["text"]) not in {"", "目录", "目錄"}
    }
    for record in records:
        blocks = [str(block[4]).strip() for block in record["body_blocks"] if str(block[4]).strip()]
        if not blocks:
            continue
        last = _compact(blocks[-1])
        if last in heading_texts:
            return _check(
                "no_orphan_headings",
                False,
                f"第 {record['public']['number']} 页末尾标题“{blocks[-1][:40]}”与正文分离（孤行标题）",
                page=record["public"]["number"],
            )
    return _check("no_orphan_headings", True, "未发现标题孤页或标题留页底")


def _paper_size_ok(records: list[dict[str, Any]]) -> bool:
    return all(record["public"]["width"] > 0 and record["public"]["height"] > 0 for record in records)


def _table_checks(docx_info: Mapping[str, Any], records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tables = docx_info.get("tables") or []
    checks: list[dict[str, Any]] = []
    if not tables:
        checks.append(_check("table_borders_visible", True, "文档不含表格"))
        checks.append(_check("table_grid_cell_widths", True, "文档不含表格"))
        return checks
    border_ok = all(table["borders_visible"] for table in tables)
    direct_detail = "；".join(
        f"表{i + 1} style={table['style_id'] or '未指定'} borders={'ok' if table['borders_visible'] else 'missing'}"
        for i, table in enumerate(tables)
    )
    checks.append(_check("table_borders_visible", border_ok, "全部表格样式具备可见边框与网格：" + direct_detail if border_ok else "存在无可见边框的表格：" + direct_detail))

    detected_cells = sum(record["public"]["table_cells"] for record in records)
    horizontal = sum(len(record["horizontal"]) for record in records)
    vertical = sum(len(record["vertical"]) for record in records)
    expected_cells = int(docx_info.get("expected_table_cells") or 0)
    pdf_ok = horizontal >= 2 and vertical >= 2 and detected_cells >= max(1, expected_cells)
    checks.append(
        _check(
            "table_borders_rendered",
            pdf_ok,
            f"PDF 可见表格边框：横线 {horizontal} 条、竖线 {vertical} 条、检出单元格 {detected_cells}/{expected_cells}",
        )
    )
    widths_ok = all(table["widths_consistent"] and table["grid_twips"] and table["columns"] > 0 for table in tables)
    bad = ["表" + str(i + 1) for i, table in enumerate(tables) if not table["widths_consistent"]]
    checks.append(
        _check(
            "table_grid_cell_widths",
            widths_ok,
            "所有表格 tblGrid 与单元格 tcW 一致（dxa）" if widths_ok else "以下表格的 tblGrid 与单元格宽度不一致：" + "、".join(bad),
        )
    )
    matrix_problems: list[str] = []
    matrix_count = 0
    for index, table in enumerate(tables):
        if _compact(table.get("first_cell") or "") != "项目":
            continue
        matrix_count += 1
        grid = table["grid_twips"]
        minimum = int(6.5 * TWIPS_PER_CM)
        if not grid or grid[0] < minimum:
            matrix_problems.append(f"表{index + 1} 首列 {_twips_to_cm(grid[0] if grid else 0)}cm 小于 6.5cm")
            continue
        others = grid[1:]
        if len(others) < 1 or max(others) - min(others) > 20:
            matrix_problems.append(f"表{index + 1} 其它列宽度不均分：{[_twips_to_cm(item) for item in others]}")
    if matrix_count == 0:
        checks.append(_check("matrix_column_width", True, "文档不含矩阵题表格"))
    else:
        checks.append(
            _check(
                "matrix_column_width",
                not matrix_problems,
                f"{matrix_count} 个矩阵题表格首列 7.0cm 且其它列均分"
                if not matrix_problems
                else "；".join(matrix_problems),
            )
        )
    return checks


def _table_token_check(docx_info: Mapping[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    """Long identifiers, dates and decimals must survive PDF extraction whole."""

    expected: Counter[str] = Counter()
    for table in docx_info.get("tables") or []:
        counts = table.get("token_counts")
        if counts:
            expected.update({str(token): int(count) for token, count in counts.items()})
        else:
            expected.update(str(token) for token in table.get("tokens") or [])
    if not expected:
        return _check("table_tokens_unbroken", True, "表格不含需防拆的长标识、日期或数值")
    observed: Counter[str] = Counter()
    for record in records:
        observed.update(unbreakable_tokens(str(record.get("sorted_text") or "")))
    missing: list[str] = []
    for token in sorted(expected):
        if observed.get(token, 0) < expected[token]:
            missing.append(token if observed.get(token, 0) == 0 else f"{token}（需{expected[token]}次，实见{observed.get(token, 0)}次）")
    total_occurrences = sum(expected.values())
    if missing:
        return _check(
            "table_tokens_unbroken",
            False,
            "PDF 表格内的带符号数值、标识或日期被拆成词片、符号丢失或出现次数不足：" + "、".join(missing[:12]),
        )
    return _check(
        "table_tokens_unbroken",
        True,
        f"PDF 表格中的 {len(expected)} 种带符号长标识、日期或数值共 {total_occurrences} 次出现均完整可读",
    )


def _text_residue_checks(records: list[dict[str, Any]], docx_info: Mapping[str, Any]) -> list[dict[str, Any]]:
    all_text = "\n".join(record["sorted_text"] for record in records)
    compact = _compact(all_text)
    latex_tokens = sorted(set(re.findall(r"\\[A-Za-z]+", all_text)))
    placeholders = [term for term in _PLACEHOLDER_TERMS if term.casefold() in all_text.casefold() or _compact(term) in compact]
    for marker in ("{{", "}}"):
        if marker in all_text:
            placeholders.append(marker)
    checks = [
        _check(
            "no_latex_residue",
            not latex_tokens,
            "渲染文本无残留 LaTeX 控制序列" if not latex_tokens else "渲染文本残留 LaTeX：" + "、".join(latex_tokens[:6]),
        ),
        _check(
            "no_placeholder_text",
            not placeholders,
            "渲染文本无占位内容" if not placeholders else "渲染文本残留占位内容：" + "、".join(placeholders[:6]),
        ),
    ]
    return checks


def _formula_check(records: list[dict[str, Any]], docx_info: Mapping[str, Any]) -> dict[str, Any]:
    math_count = int(docx_info.get("math_count") or 0)
    if math_count == 0:
        return _check("formula_rendered", True, "文档不含公式")
    fonts = [font for record in records for font in record["fonts"]]
    page_text = "".join(record["sorted_text"] for record in records)
    math_font = any(any(hint in font for hint in ("OpenSymbol", "CambriaMath", "Cambria Math", "STIX", "DejaVuMath")) for font in fonts)
    math_chars = sorted({char for char in page_text if char in _MATH_CHARS})
    ok = bool(math_font or math_chars) and math_count > 0
    return _check(
        "formula_rendered",
        ok,
        f"检测到 {math_count} 个原生 OMML 公式；PDF 数学字形/字符={','.join(math_chars[:12]) or '字体回退'}"
        if ok
        else f"DOCX 含 {math_count} 个 OMML 公式但 PDF 未见任何公式渲染痕迹",
    )


def _reader_label_check(records: list[dict[str, Any]], report_model: Mapping[str, Any] | None) -> dict[str, Any]:
    if report_model is None:
        return _check("reader_labels_and_units", True, "非组合报告文档，不适用读者化图表标签检查")
    compact_pdf = _compact("\n".join(record["sorted_text"] for record in records))
    expected: list[str] = []
    for figure in report_model.get("figures") or []:
        for key in ("title", "caption", "x_label", "y_label", "x_unit", "y_unit"):
            value = str(figure.get(key) or "").strip()
            if value:
                expected.append(value)
    for table in report_model.get("tables") or []:
        title = str(table.get("title") or "").strip()
        if title:
            expected.append(title)
    missing = []
    for value in dict.fromkeys(expected):
        if _compact(value) not in compact_pdf:
            missing.append(value)
    if missing:
        return _check("reader_labels_and_units", False, "PDF 缺少读者化标题/标签/单位/图注：" + "、".join(missing[:6]))
    return _check("reader_labels_and_units", True, f"PDF 含全部读者化标题、标签、单位与图注（{len(dict.fromkeys(expected))} 项）")


def _rehearsal_check(records: list[dict[str, Any]], docx_info: Mapping[str, Any], report_model: Mapping[str, Any] | None) -> dict[str, Any]:
    expected = False
    if report_model is not None:
        meta = report_model.get("meta") or {}
        expected = meta.get("data_origin") == "simulated" or meta.get("release_class") == "rehearsal"
    if not expected:
        return _check("rehearsal_marking", True, "非演练文档或无需演练标记")
    marked_pages = [record["public"]["number"] for record in records if SIMULATION_MARKER in record["sorted_text"]]
    all_pages = len(records) > 0 and len(marked_pages) == len(records)
    ok = bool(docx_info.get("rehearsal_marked")) and all_pages
    detail = (
        f"首页与全部 {len(records)} 页页眉持续显示“{SIMULATION_MARKER}”且 core properties 已标记"
        if ok
        else f"演练标记不完整：正文首段/core 标记={'ok' if docx_info.get('rehearsal_marked') else 'missing'}，含标记页面={len(marked_pages)}/{len(records)}"
    )
    return _check("rehearsal_marking", ok, detail)


def evaluate_layout(
    docx_info: Mapping[str, Any],
    records: list[dict[str, Any]],
    report_model: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate every §7.5 rule against inspected DOCX + rendered PDF data."""

    checks: list[dict[str, Any]] = []
    page_count = len(records)
    checks.append(
        _check(
            "pages_rendered",
            page_count >= 1 and _paper_size_ok(records),
            f"LibreOffice 成功渲染 {page_count} 页，页面尺寸有效" if page_count else "PDF 没有任何页面",
        )
    )
    blank_pages = [record["public"]["number"] for record in records if record["public"]["blank"]]
    checks.append(
        _check(
            "no_blank_pages",
            not blank_pages,
            "所有页面均有内容" if not blank_pages else "存在空白页：第 " + "、".join(str(item) for item in blank_pages) + " 页",
            page=blank_pages[0] if blank_pages else None,
        )
    )
    checks.append(_toc_check(docx_info, records))
    checks.extend(_table_checks(docx_info, records))
    checks.append(_table_token_check(docx_info, records))
    checks.append(_orphan_check(docx_info, records))
    checks.extend(_text_residue_checks(records, docx_info))
    checks.append(_formula_check(records, docx_info))
    checks.append(_reader_label_check(records, report_model))
    checks.append(_rehearsal_check(records, docx_info, report_model))
    return checks


def run_layout_check(
    docx_path: Path,
    *,
    target_ref: str,
    target_sha256: str,
    report_model: Mapping[str, Any] | None = None,
    target_path: str | None = None,
) -> dict[str, Any]:
    """Render the target to PDF and return a schema-shaped ``layout_report``.

    Raises ``DEPENDENCY_MISSING`` (exit 6) before touching the project when
    LibreOffice or PyMuPDF is unavailable. Layout violations are reported in
    the returned document (``passed`` is false) for the command layer to turn
    into ``LAYOUT_CHECK_FAILED`` (exit 5).
    """

    soffice, fitz = require_layout_dependencies()
    target = Path(docx_path).resolve()
    docx_info = inspect_docx_structure(target)
    from mrp.engine.render.docx import validate_docx

    structural = validate_docx(target, object_name=target_ref)
    docx_info["math_count"] = structural["math_count"]
    docx_info["rehearsal_marked"] = structural["rehearsal_marked"]
    pdf_path, workdir = convert_docx_to_pdf(soffice, target)
    try:
        document = fitz.open(str(pdf_path))
        try:
            records = [_page_record(page, index + 1) for index, page in enumerate(document)]
        finally:
            document.close()
    finally:
        workdir.cleanup()
    checks = evaluate_layout(docx_info, records, report_model)
    report = {
        "schema_version": "2.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "target": {"ref": target_ref, "path": target_path or target.name, "sha256": target_sha256},
        "tools": {"libreoffice": _libreoffice_version(soffice), "pymupdf": pymupdf_version(fitz)},
        "pages": [record["public"] for record in records],
        "checks": checks,
        "passed": all(item["ok"] for item in checks),
    }
    return report
