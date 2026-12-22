"""Read-only v2 skill and bundle self-check (design section 8.2 validate --skill-dir)."""

from __future__ import annotations

import ast
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from mrp.domain.errors import ErrorCode, MrpError

RUNTIME_REFERENCES = (
    "workflow.md",
    "socratic-collaboration.md",
    "problem-definition.md",
    "research-design.md",
    "data-collection.md",
    "measurement-questionnaire.md",
    "sampling-estimation.md",
    "fieldwork-quality.md",
    "data-quality.md",
    "analysis-selection.md",
    "forecasting.md",
    "reporting-review.md",
    "ethics-integrity.md",
)
EXPECTED_SCHEMAS = (
    "analysis-plan-v2.schema.json",
    "forecast-plan-v2.schema.json",
    "layout-report-v2.schema.json",
    "manifest-v2.schema.json",
    "quality-plan-v2.schema.json",
    "questionnaire-plan-v2.schema.json",
    "report-model-v2.schema.json",
    "report-spec-v2.schema.json",
    "review-v2.schema.json",
    "revision-v2.schema.json",
    "sampling-plan-v2.schema.json",
    "simulation-plan-v2.schema.json",
    "state-v2.schema.json",
)
EXPECTED_ASSETS = (
    "reference-academic.docx",
    "reference-professional.docx",
    "reference-questionnaire.docx",
    "reference.docx",
)
EXPECTED_TEMPLATES = ("academic.md", "professional.md")


def _frontmatter(skill_path: Path, errors: list[str]) -> dict[str, str]:
    try:
        lines = skill_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        errors.append("SKILL.md 无法读取：" + str(exc))
        return {}
    if not lines or lines[0].strip() != "---":
        errors.append("SKILL.md 必须以 YAML frontmatter 开始")
        return {}
    try:
        end = lines.index("---", 1)
    except ValueError:
        errors.append("SKILL.md frontmatter 未闭合")
        return {}
    data: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        if ":" not in line:
            errors.append("SKILL.md frontmatter 行格式无效：" + line)
            continue
        key, value = line.split(":", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def validate_skill(skill_dir: Path) -> dict[str, Any]:
    """Validate a source tree or unpacked bundle before it is shipped."""

    root = Path(skill_dir).resolve()
    errors: list[str] = []
    if not root.is_dir():
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(root),
            reason="技能目录不存在",
            fix=["传入仓库根目录或解包后的 v2 bundle 目录"],
        )
    skill_path = root / "SKILL.md"
    if not skill_path.is_file():
        errors.append("缺少 SKILL.md")
        skill_text = ""
    else:
        skill_text = skill_path.read_text(encoding="utf-8")
        frontmatter = _frontmatter(skill_path, errors)
        if set(frontmatter) != {"name", "description"}:
            errors.append("SKILL.md frontmatter 只能包含 name 与 description")
        if frontmatter.get("name") != "market-research-pipeline":
            errors.append("SKILL.md frontmatter 的 name 必须为 market-research-pipeline")
        if not frontmatter.get("description"):
            errors.append("SKILL.md description 不能为空")
        lowered = skill_text.lower()
        for forbidden in ("mrp_core", "pipeline-state.json", "project-state.json"):
            if forbidden in lowered:
                errors.append("SKILL.md 仍描述 v1 资产：" + forbidden)

    references_dir = root / "references"
    references = sorted(references_dir.glob("*.md")) if references_dir.is_dir() else []
    reference_names = {path.name for path in references}
    for name in RUNTIME_REFERENCES:
        if name not in reference_names:
            errors.append("缺少 v2 references 文档：" + name)
        elif (references_dir / name).stat().st_size < 200:
            errors.append("references 文档内容过短：" + name)
    for name in sorted(reference_names - set(RUNTIME_REFERENCES)):
        errors.append("references 含有未登记的旧文档：" + name)

    from mrp.cli.commands import command_names

    registered = list(command_names())
    missing_in_skill = [
        name
        for name in registered
        if not re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", skill_text)
    ]
    if missing_in_skill:
        errors.append("SKILL.md 未说明 CLI 命令：" + "、".join(missing_in_skill))
    mentioned = sorted(set(re.findall(r"\bmrp\s+([a-z][a-z-]*)", skill_text)))
    unknown_in_skill = [name for name in mentioned if name not in registered and name not in {"version"}]
    if unknown_in_skill:
        errors.append("SKILL.md 提及未注册的命令：" + "、".join(unknown_in_skill))

    package_dir = root / "src" / "mrp"
    python_files: list[Path] = []
    if not package_dir.is_dir():
        errors.append("缺少 v2 包目录 src/mrp（应包含源码与内嵌资源）")
    else:
        python_files = sorted(package_dir.rglob("*.py"))
        if not python_files:
            errors.append("src/mrp 中没有 Python 模块")
        for path in python_files:
            try:
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (SyntaxError, UnicodeDecodeError) as exc:
                errors.append("Python 语法错误 " + str(path.relative_to(root)) + "：" + str(exc))

    entry = root / "scripts" / "mrp.py"
    if not entry.is_file():
        errors.append("缺少 v2 入口 scripts/mrp.py")
    else:
        entry_text = entry.read_text(encoding="utf-8")
        if "mrp_core" in entry_text:
            errors.append("scripts/mrp.py 仍导入 v1 mrp_core")
        try:
            ast.parse(entry_text, filename=str(entry))
        except SyntaxError as exc:
            errors.append("入口 scripts/mrp.py 语法错误：" + str(exc))
        if "mrp.cli.main" not in entry_text and "mrp.cli" not in entry_text:
            errors.append("scripts/mrp.py 未指向 v2 CLI")

    resources = package_dir / "resources"
    schema_dir = resources / "schemas"
    schemas = sorted(schema_dir.glob("*.schema.json")) if schema_dir.is_dir() else []
    schema_names = {path.name for path in schemas}
    for name in EXPECTED_SCHEMAS:
        if name not in schema_names:
            errors.append("包内缺少 Schema：" + name)
    for extra in sorted(schema_names - set(EXPECTED_SCHEMAS)):
        errors.append("包内含有未登记的 Schema：" + extra)
    for path in schemas:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(document)
        except Exception as exc:  # noqa: BLE001 - report every invalid schema in one pass
            errors.append("Schema 无效 " + path.name + "：" + str(exc))

    asset_dir = resources / "assets"
    asset_names = sorted(path.name for path in asset_dir.glob("*.docx")) if asset_dir.is_dir() else []
    for name in EXPECTED_ASSETS:
        if name not in asset_names:
            errors.append("包内缺少参考模板：" + name)
            continue
        path = asset_dir / name
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                    errors.append("参考模板不是有效 DOCX：" + name)
                if archive.testzip() is not None:
                    errors.append("参考模板压缩包损坏：" + name)
        except (OSError, zipfile.BadZipFile) as exc:
            errors.append("参考模板无效 " + name + "：" + str(exc))

    template_dir = resources / "templates"
    for name in EXPECTED_TEMPLATES:
        path = template_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            errors.append("包内缺少报告模板：" + name)

    if errors:
        raise MrpError(
            ErrorCode.RESOURCE_INVALID,
            object="skill:" + str(root),
            reason="v2 技能自检失败（" + str(len(errors)) + " 项）：" + "；".join(errors[:12]),
            fix=[
                "修正 SKILL.md 与 references，使协议覆盖全部已注册 CLI 命令",
                "确认 src/mrp/resources 中 Schema、参考模板和报告模板齐全",
                "重新构建 bundle 或 wheel 后再次运行 mrp validate --skill-dir <dir>",
            ],
            details={"errors": errors},
        )
    return {
        "skill": str(root),
        "format": "v2",
        "runtime_references": len(references),
        "python_files": len(python_files),
        "schemas": len(schemas),
        "assets": len(EXPECTED_ASSETS),
        "templates": len(EXPECTED_TEMPLATES),
        "commands": registered,
        "status": "ok",
    }
