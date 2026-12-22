"""DOCX rendering, layout repair, page-level acceptance and manifest v2 (Step 9)."""

from __future__ import annotations

from mrp.engine.render.docx import (
    DOCUMENT_KINDS,
    SIMULATION_MARKER,
    finalize_docx_layout,
    mark_rehearsal,
    reference_docx_file,
    render_questionnaire_docx,
    sampling_plan_markdown,
    validate_docx,
)
from mrp.engine.render.layout import (
    evaluate_layout,
    inspect_docx_structure,
    require_layout_dependencies,
    run_layout_check,
)
from mrp.engine.render.manifest import (
    layout_release_reasons,
    refresh_manifest,
)
from mrp.engine.render.pandoc import (
    find_pandoc,
    inspect_markdown_math,
    pandoc_version,
    require_pandoc,
    run_pandoc_docx,
)

__all__ = [
    "DOCUMENT_KINDS",
    "SIMULATION_MARKER",
    "evaluate_layout",
    "finalize_docx_layout",
    "find_pandoc",
    "inspect_docx_structure",
    "inspect_markdown_math",
    "layout_release_reasons",
    "mark_rehearsal",
    "pandoc_version",
    "reference_docx_file",
    "refresh_manifest",
    "render_questionnaire_docx",
    "require_layout_dependencies",
    "require_pandoc",
    "run_layout_check",
    "run_pandoc_docx",
    "sampling_plan_markdown",
    "validate_docx",
]
