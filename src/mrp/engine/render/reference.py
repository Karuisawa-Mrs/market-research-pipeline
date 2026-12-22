"""Generators for the four DOCX reference templates used by the v2 renderer.

This maintenance generator writes the shipped templates to
``src/mrp/resources/assets``; runtime rendering reads them through
``mrp.resources`` like every other embedded resource.

Compared with the v1 reference documents these templates define both the
``Table`` and ``Table Grid`` styles with explicit borders, header shading and
cell margins, so tables produced by Pandoc or python-docx never degenerate into
bare paragraphs. Heading styles carry keep-with-next / keep-lines / widow
control and the body fonts include East Asian fallbacks.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

REFERENCE_PROFILES: dict[str, str] = {
    "reference.docx": "academic",
    "reference-academic.docx": "academic",
    "reference-professional.docx": "professional",
    "reference-questionnaire.docx": "academic",
}
#: Pandoc 3.x assigns this paragraph style inside pipe-table cells but does
#: not define it. Without the definition LibreOffice can draw borders apart
#: from text and drop the cell text from the extracted page layer.
PANDOC_COMPACT_STYLE = "Compact"
#: Other paragraph styles Pandoc 3.x can emit for captioned figures without
#: defining them in the reference document.
PANDOC_COMPAT_PARAGRAPH_STYLES: tuple[str, ...] = (
    PANDOC_COMPACT_STYLE,
    "CaptionedFigure",
    "ImageCaption",
)

TABLE_BORDER_COLOR = "595959"
TABLE_HEADER_FILL = "E7E6E6"


def set_east_asia_font(style, name: str, western: str | None = None) -> None:
    style.font.name = western or name
    style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), name)


def add_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = " PAGE "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instruction, separate, end])


def add_math_defaults(document: Document) -> None:
    settings = document.settings._element
    if settings.find(qn("m:mathPr")) is not None:
        return
    math_properties = OxmlElement("m:mathPr")
    math_font = OxmlElement("m:mathFont")
    math_font.set(qn("m:val"), "Cambria Math")
    math_properties.append(math_font)
    settings.append(math_properties)


def add_custom_style(document: Document, name: str, font: str, size: float, bold: bool = False):
    styles = document.styles
    style = styles[name] if name in styles else styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    set_east_asia_font(style, font, "Times New Roman")
    style.font.size = Pt(size)
    style.font.bold = bold
    return style


def _ensure_tbl_pr(style_element):
    tbl_pr = style_element.find(qn("w:tblPr"))
    if tbl_pr is None:
        tbl_pr = OxmlElement("w:tblPr")
        style_element.append(tbl_pr)
    return tbl_pr


def _apply_table_borders(style_element) -> None:
    """Give one table style visible single-line borders on every edge."""

    tbl_pr = _ensure_tbl_pr(style_element)
    for existing in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(existing)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "6")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), TABLE_BORDER_COLOR)
        borders.append(element)
    tbl_pr.append(borders)


def _apply_table_cell_margins(style_element) -> None:
    tbl_pr = _ensure_tbl_pr(style_element)
    for existing in tbl_pr.findall(qn("w:tblCellMar")):
        tbl_pr.remove(existing)
    margins = OxmlElement("w:tblCellMar")
    for edge, width in (("top", 60), ("left", 100), ("bottom", 60), ("right", 100)):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:w"), str(width))
        element.set(qn("w:type"), "dxa")
        margins.append(element)
    tbl_pr.append(margins)


def _apply_first_row_formatting(style_element) -> None:
    for existing in style_element.findall(qn("w:tblStylePr")):
        style_element.remove(existing)
    header = OxmlElement("w:tblStylePr")
    header.set(qn("w:type"), "firstRow")
    run_properties = OxmlElement("w:rPr")
    bold = OxmlElement("w:b")
    run_properties.append(bold)
    header.append(run_properties)
    cell_properties = OxmlElement("w:tcPr")
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), TABLE_HEADER_FILL)
    cell_properties.append(shading)
    header.append(cell_properties)
    style_element.append(header)


def ensure_table_style(document: Document, name: str, body_font: str):
    """Return a real table style carrying borders, padding and header shading."""

    styles = document.styles
    if name in styles:
        style = styles[name]
    else:
        style = styles.add_style(name, WD_STYLE_TYPE.TABLE)
    style.font.name = "Times New Roman"
    style.font.size = Pt(9)
    rpr = style.element.find(qn("w:rPr"))
    if rpr is not None:
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.insert(0, fonts)
        fonts.set(qn("w:eastAsia"), body_font)
        fonts.set(qn("w:ascii"), "Times New Roman")
        fonts.set(qn("w:hAnsi"), "Times New Roman")
    _apply_table_borders(style.element)
    _apply_table_cell_margins(style.element)
    if name == "Table":
        _apply_first_row_formatting(style.element)
    return style


def _configure_page(document: Document, profile: str) -> tuple[str, WD_LINE_SPACING]:
    section = document.sections[0]
    section.start_type = WD_SECTION_START.NEW_PAGE
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    if profile == "professional":
        section.top_margin = Cm(2.2)
        section.bottom_margin = Cm(2.2)
        section.left_margin = Cm(2.3)
        section.right_margin = Cm(2.3)
        return "微软雅黑", WD_LINE_SPACING.SINGLE
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(2.8)
    section.right_margin = Cm(2.6)
    return "宋体", WD_LINE_SPACING.ONE_POINT_FIVE


def _configure_styles(document: Document, body_font: str, line_spacing: WD_LINE_SPACING) -> None:
    normal = document.styles["Normal"]
    set_east_asia_font(normal, body_font, "Times New Roman")
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing_rule = line_spacing
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.widow_control = True

    heading_specs = {
        "Title": ("黑体", 18),
        "Heading 1": ("黑体", 16),
        "Heading 2": ("黑体", 14),
        "Heading 3": ("黑体", 12),
    }
    for style_name, (font_name, size) in heading_specs.items():
        style = document.styles[style_name]
        set_east_asia_font(style, font_name, "Arial")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        paragraph_format = style.paragraph_format
        # keepNext keeps the heading with its following paragraph; keepLines and
        # widowControl stop a heading from being split or stranded at page foot.
        paragraph_format.keep_with_next = True
        paragraph_format.keep_together = True
        paragraph_format.widow_control = True

    for name in ("Table", "Table Grid"):
        ensure_table_style(document, name, body_font)

    styles = document.styles
    for style_name in PANDOC_COMPAT_PARAGRAPH_STYLES:
        if style_name in styles:
            style = styles[style_name]
        else:
            style = styles.add_style(style_name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = styles["Normal"]
        set_east_asia_font(style, body_font, "Times New Roman")
        style.font.size = Pt(9 if style_name == PANDOC_COMPACT_STYLE else 10.5)
        style.paragraph_format.space_before = Pt(0)
        style.paragraph_format.space_after = Pt(0)
        style.paragraph_format.line_spacing = 1.0 if style_name == PANDOC_COMPACT_STYLE else line_spacing
        style.paragraph_format.widow_control = True

    add_custom_style(document, "Question", "黑体", 10.5, bold=True)
    add_custom_style(document, "Option", body_font, 10.5)
    routing = add_custom_style(document, "Routing Note", "楷体", 9)
    routing.font.italic = True
    notice = add_custom_style(document, "Simulation Notice", "黑体", 11, bold=True)
    notice.font.color.rgb = RGBColor(192, 0, 0)
    caption = document.styles["Caption"]
    set_east_asia_font(caption, body_font, "Times New Roman")
    caption.font.size = Pt(9)
    caption.font.italic = False
    caption.font.color.rgb = RGBColor(64, 64, 64)


def create_reference(path: Path, profile: str) -> None:
    """Write one styled reference DOCX for an audience profile."""

    if profile not in ("academic", "professional"):
        raise ValueError("未知的参考模板画像：" + str(profile))
    document = Document()
    body_font, line_spacing = _configure_page(document, profile)
    _configure_styles(document, body_font, line_spacing)
    add_math_defaults(document)
    add_page_number(document.sections[0].footer.paragraphs[0])

    properties = document.core_properties
    properties.title = f"Market Research Pipeline {profile.title()} Reference"
    properties.subject = "DOCX style reference"
    properties.author = "market-research-pipeline"
    properties.keywords = "market research, survey, forecasting, reproducibility"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)


def render_resource_dir() -> Path:
    """Return the source-tree resources directory used by the maintenance generator."""

    return Path(__file__).resolve().parents[2] / "resources"


def build_reference_documents(directory: Path | None = None) -> list[Path]:
    """(Re)generate all four reference templates and return their paths."""

    target = Path(directory) if directory is not None else render_resource_dir() / "assets"
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, profile in REFERENCE_PROFILES.items():
        path = target / name
        create_reference(path, profile)
        written.append(path)
    return written


if __name__ == "__main__":  # pragma: no cover - maintenance entry
    for written_path in build_reference_documents():
        print(written_path)
