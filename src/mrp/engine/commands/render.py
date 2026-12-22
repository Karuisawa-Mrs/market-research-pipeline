"""Engine commands ``render`` and ``layout-check`` (Step 9, design section 8.2).

``render`` validates every input before touching the project, renders into a
private temporary directory, repairs layout and validates the produced DOCX,
then commits files, artifact registrations, invalidation and manifest v2 in a
single transaction. ``layout-check`` renders the registered DOCX through
LibreOffice/PyMuPDF, records a hash-bound ``layout_report`` artifact and exits 5
when any page-level rule fails.
"""

from __future__ import annotations

import importlib.metadata
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.domain.hashing import canonical_sha256, sha256_bytes, sha256_file
from mrp.domain.ids import new_run_id, next_id
from mrp.engine import invalidation, provenance, registry, transaction
from mrp.engine import plans as plan_engine
from mrp.engine.lock import project_lock
from mrp.engine.mode import MODE_DELIVERABLES
from mrp.engine.outcomes import ArtifactStatus
from mrp.engine.render import docx as docx_engine
from mrp.engine.render import layout as layout_engine
from mrp.engine.render import manifest as render_manifest
from mrp.engine.render import pandoc as pandoc_engine
from mrp.engine.render.safety import MAX_AST_JSON_BYTES, MAX_MARKDOWN_BYTES
from mrp.engine.report import compose as report_compose
from mrp.engine.results import json_safe
from mrp.engine.schemas import REPORT_MODEL_SCHEMA, validate_document
from mrp.engine.state import load_state, utc_now

__all__ = ["layout_check_command", "render_command"]

_ACTIVE = frozenset({ArtifactStatus.SUCCEEDED.value, ArtifactStatus.PARTIAL.value})
_HISTORY = frozenset({ArtifactStatus.INVALIDATED.value, ArtifactStatus.SUPERSEDED.value})

_DOCX_KIND_BY_DOCUMENT = {
    "research-design": "research_design_docx",
    "questionnaire": "questionnaire_docx",
    "sampling-fieldwork": "sampling_fieldwork_docx",
    "report": "report_docx",
}
_DEFAULT_OUTPUT = {
    "research-design": "deliverables/research-design.docx",
    "questionnaire": "deliverables/questionnaire.docx",
    "sampling-fieldwork": "deliverables/sampling-fieldwork-plan.docx",
    "report": "deliverables/report.docx",
}
_REHEARSAL_OUTPUT = "deliverables/report-simulated.docx"
_DOCX_KINDS = frozenset(_DOCX_KIND_BY_DOCUMENT.values())
_DOCUMENT_BY_DOCX_KIND = {value: key for key, value in _DOCX_KIND_BY_DOCUMENT.items()}


def _python_docx_version() -> str:
    try:
        return importlib.metadata.version("python-docx")
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover - core dependency
        return "unknown"


def _read_text(path: Path, *, label: str, max_bytes: int = MAX_AST_JSON_BYTES) -> str:
    target = Path(path)
    try:
        with target.open("rb") as handle:
            data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise MrpError(
                ErrorCode.RENDER_VALIDATION_FAILED,
                object=str(target),
                reason=f"{label}超过读取上限：{max_bytes} 字节",
                fix=["缩小文件或拆分内容后重试"],
                details={"limit": max_bytes},
                exit_code=ExitCode.EXECUTION_FAILED,
            )
        return data.decode("utf-8")
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(target),
            reason=f"{label}不存在：{target}",
            fix=[f"确认路径并重新提供{label}"],
        ) from exc
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(target),
            reason=f"{label}不是有效的 UTF-8 文本：{exc}",
            fix=["将文件另存为 UTF-8 编码后重试"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(target),
            reason=f"无法读取{label}：{exc}",
            fix=["检查文件读取权限后重试"],
        ) from exc


def _read_json(path: Path, *, label: str) -> dict[str, Any]:
    text = _read_text(path, label=label)
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(path),
            reason=f"{label}不是合法 JSON：{exc}",
            fix=["修正 JSON 语法后重试"],
        ) from exc
    if not isinstance(document, dict):
        raise MrpError(
            ErrorCode.INVALID_JSON,
            object=str(path),
            reason=f"{label}的顶层必须是 JSON 对象",
            fix=["按 Schema 提供 JSON 对象"],
        )
    return document


def _allocate_artifact_ids(state: dict[str, Any], count: int) -> list[str]:
    existing = [str(item["id"]) for item in state["artifacts"]]
    allocated: list[str] = []
    for _ in range(count):
        aid = next_id("artifact", existing)
        allocated.append(aid)
        existing.append(aid)
    return allocated


def _verify_registered_file(root: Path, artifact: dict[str, Any], *, label: str) -> Path:
    path = root / str(artifact["path"])
    if not path.is_file():
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(artifact["id"]),
            reason=f"{label}文件缺失：{artifact['path']}",
            fix=["重新生成该产物后再运行 render"],
            details={"artifact_id": artifact["id"], "path": artifact["path"], "problem": "missing"},
        )
    actual = sha256_file(path)
    if actual != artifact["sha256"]:
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(artifact["id"]),
            reason=f"{label}文件哈希与登记值不一致：{artifact['path']}",
            fix=["不要手工编辑受管产物；请重新运行生成该产物的命令"],
            details={
                "artifact_id": artifact["id"],
                "path": artifact["path"],
                "expected_sha256": artifact["sha256"],
                "actual_sha256": actual,
            },
        )
    return path


def _resolve_document_input(root: Path, input_value: str) -> Path:
    candidate = Path(input_value)
    if not candidate.is_absolute():
        project_candidate = root / candidate
        candidate = project_candidate if project_candidate.exists() else candidate.resolve()
    if not candidate.is_file():
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(input_value),
            reason=f"待渲染的文档源不存在：{input_value}",
            fix=["确认 Markdown/JSON 文件路径，或先运行 mrp report compose 生成报告源"],
        )
    return candidate


def _resolve_report_binding(
    root: Path, state: dict[str, Any], input_value: str
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Resolve an active report_source + report_model pair and re-verify it."""

    artifact: dict[str, Any] | None = None
    if input_value.startswith("AR-"):
        artifact = registry.find_artifact(state, input_value)
        if artifact is None or artifact["kind"] != "report_source":
            raise MrpError(
                ErrorCode.INVALID_ARGUMENT,
                object=input_value,
                reason="report 渲染的产物标识必须是有效的 report_source 产物",
                fix=["运行 mrp resume 或查看 state.artifacts 中 kind=report_source 的产物 id"],
            )
    else:
        candidate = Path(input_value)
        if not candidate.is_absolute():
            candidate = root / candidate
        try:
            relative = candidate.resolve().relative_to(root).as_posix()
        except ValueError:
            relative = ""
        matches = [
            item
            for item in state["artifacts"]
            if item["kind"] == "report_source"
            and item["path"] == relative
            and item["status"] in _ACTIVE
        ]
        if matches:
            artifact = matches[-1]
    if artifact is None:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(input_value),
            reason="报告 DOCX 只能从已登记且有效的 report_source 渲染，未找到对应的组合报告源",
            fix=[
                "先运行 mrp report compose --dir <project> --spec <spec.json> --narrative <narrative.md>",
                "再用返回的 report_source 产物 id 作为 mrp render --kind report --input <AR-id>",
            ],
        )
    if artifact["status"] not in _ACTIVE:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(artifact["id"]),
            reason=f"报告源 {artifact['id']} 状态为 {artifact['status']}，已不再有效",
            fix=["重新运行 mrp report compose 生成新的报告源后再渲染"],
        )
    source_path = _verify_registered_file(root, artifact, label="report_source")
    markdown = _read_text(
        source_path, label="report_source", max_bytes=MAX_MARKDOWN_BYTES
    )

    model_id = next(
        (
            ref
            for ref in artifact.get("depends_on") or []
            if (registry.find_artifact(state, ref) or {}).get("kind") == "report_model"
        ),
        None,
    )
    model_artifact = registry.find_artifact(state, model_id) if model_id else None
    if model_artifact is None:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(artifact["id"]),
            reason="报告源缺少绑定的 report_model 产物，无法在渲染前复验来源与数字",
            fix=["重新运行 mrp report compose 生成成对的 report_model 与 report_source"],
        )
    if model_artifact["status"] not in _ACTIVE:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(model_artifact["id"]),
            reason=f"报告模型状态为 {model_artifact['status']}，不能作为渲染依据",
            fix=["重新运行 mrp report compose，并使用新报告源渲染"],
        )
    model_path = _verify_registered_file(root, model_artifact, label="report_model")
    model_doc = json.loads(_read_text(model_path, label="report_model"))
    validate_document(model_doc, REPORT_MODEL_SCHEMA)
    body_without_hash = {key: value for key, value in model_doc.items() if key != "snapshot_sha256"}
    if canonical_sha256(body_without_hash) != model_doc["snapshot_sha256"]:
        raise MrpError(
            ErrorCode.HASH_MISMATCH,
            object=str(model_artifact["id"]),
            reason="report_model 的 snapshot_sha256 与内容不一致",
            fix=["重新运行 mrp report compose 生成新的报告模型"],
        )
    bound_result_ids = [str(item["ref"]) for item in (model_doc["sources"].get("artifacts") or [])]
    provenance.check_result_bindings(
        state,
        artifact_ids=bound_result_ids,
        release_class=state["release"].get("release_class"),
        object_name=str(artifact["id"]),
    )
    report_compose.verify_composed_report(
        markdown,
        model_doc,
        object_name=str(artifact["id"]),
        exit_code=ExitCode.ACCEPTANCE_FAILED,
    )
    return artifact, model_doc, markdown


def _inject_static_toc(markdown: str) -> str:
    """Insert a visible, pre-populated table of contents after the H1 title."""

    lines = markdown.splitlines()
    title_index = next((i for i, line in enumerate(lines) if re.match(r"^#\s+\S+", line)), None)
    if title_index is None:
        return markdown
    entries: list[str] = []
    in_fence = False
    for line in lines:
        if re.match(r"^\s*(```|~~~)", line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^(#{2,3})\s+(.+?)\s*$", line)
        if match and match.group(2).strip() not in {"目录"}:
            indent = "" if len(match.group(1)) == 2 else "  "
            entries.append(f"{indent}- {match.group(2).strip()}")
    if not entries:
        return markdown
    toc = ["", "## 目录", "", *entries, ""]
    return "\n".join([*lines[: title_index + 1], *toc, *lines[title_index + 1 :]]) + "\n"


def _prepare_render(
    root: Path,
    state: dict[str, Any],
    *,
    kind: str,
    input_value: str,
    profile: str | None,
    toc: bool,
) -> dict[str, Any]:
    """Render into a temporary directory and return validated staged outputs."""

    if kind not in docx_engine.DOCUMENT_KINDS:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--kind",
            reason=f"未知的文档类型：{kind}",
            fix=["使用下列类型之一：" + "、".join(docx_engine.DOCUMENT_KINDS)],
        )
    if profile is not None and profile not in ("academic", "professional"):
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--profile",
            reason=f"未知的文档画像：{profile}",
            fix=["使用 academic 或 professional，或省略 --profile 使用项目默认画像"],
        )
    workdir = tempfile.TemporaryDirectory(prefix="mrp-render-")
    temp_root = Path(workdir.name)
    output = temp_root / "document.docx"
    plan_document: dict[str, Any] | None = None
    plan_record: dict[str, Any] | None = None
    report_artifact: dict[str, Any] | None = None
    report_model_doc: dict[str, Any] | None = None
    dictionary_bytes: bytes | None = None
    dictionary_meta: dict[str, Any] | None = None
    pandoc_version: str | None = None
    try:
        if kind == "report":
            report_artifact, report_model_doc, markdown = _resolve_report_binding(root, state, input_value)
            model_profile = str(report_model_doc["meta"]["profile"])
            if profile is not None and profile != model_profile:
                raise MrpError(
                    ErrorCode.INVALID_ARGUMENT,
                    object="--profile",
                    reason=f"--profile={profile} 与 report_model 绑定的画像 {model_profile} 不一致",
                    fix=["省略 --profile 使用报告模型画像，或按目标画像重新运行 mrp report compose"],
                )
            chosen_profile = model_profile
            rehearsal = bool(
                report_model_doc["meta"].get("data_origin") == "simulated"
                or report_model_doc["meta"].get("release_class") == "rehearsal"
                or state["release"].get("release_class") == "rehearsal"
            )
            source_path = root / str(report_artifact["path"])
            markdown_name = str(report_artifact["id"])
        elif kind == "questionnaire":
            plan = plan_engine.require_confirmed_plan(state, input_value, root)
            if plan["type"] != "questionnaire":
                raise MrpError(
                    ErrorCode.INVALID_ARGUMENT,
                    object=input_value,
                    reason=f"问卷渲染需要 questionnaire 计划，{plan['id']} 的类型是 {plan['type']}",
                    fix=["传入已确认的 questionnaire 计划 id（PL-xxx）"],
                )
            plan_record = plan
            plan_document = _read_json(root / plan["path"], label="questionnaire 计划")
            docx_engine.validate_questionnaire_spec(plan_document)
            with docx_engine.reference_docx_file("questionnaire") as template:
                result = docx_engine.render_questionnaire_docx(plan_document, template, output)
            docx_engine.finalize_docx_layout(output, auto_fit=False)
            validation = docx_engine.validate_docx(
                output,
                expected_text=result["expected_text"],
                expected_tables=None,
                object_name=plan["id"],
            )
            validation.update(
                {
                    "renderer": "python-docx",
                    "python_docx_version": _python_docx_version(),
                    "item_count": result["item_count"],
                    "variable_count": result["variable_count"],
                    "profile": "academic",
                    "kind": kind,
                }
            )
            dictionary_csv = docx_engine.questionnaire_dictionary_csv(plan_document)
            dictionary_bytes = dictionary_csv
            dictionary_meta = {
                "item_count": result["item_count"],
                "variable_count": result["variable_count"],
                "sha256": sha256_bytes(dictionary_csv),
            }
            chosen_profile = "academic"
            rehearsal = False
            markdown = ""
            source_path = output
            markdown_name = ""
        else:
            chosen_profile = profile or str(state["audience_profile"])
            rehearsal = False
            markdown = ""
            source_path = output
            markdown_name = kind
            if kind == "research-design":
                source_path = _resolve_document_input(root, input_value)
                markdown = _read_text(
        source_path, label="研究设计 Markdown", max_bytes=MAX_MARKDOWN_BYTES
    )
                markdown_name = source_path.name
            elif kind == "sampling-fieldwork":
                plan = plan_engine.require_confirmed_plan(state, input_value, root)
                if plan["type"] != "sampling":
                    raise MrpError(
                        ErrorCode.INVALID_ARGUMENT,
                        object=input_value,
                        reason=f"抽样方案渲染需要 sampling 计划，{plan['id']} 的类型是 {plan['type']}",
                        fix=["传入已确认的 sampling 计划 id（PL-xxx）"],
                    )
                plan_record = plan
                plan_document = _read_json(root / plan["path"], label="sampling 计划")
                validate_document(plan_document, "sampling-plan-v2.schema.json")
                markdown = docx_engine.sampling_plan_markdown(plan_document, state["title"])
                source_path = temp_root / "sampling-fieldwork.md"
                source_path.write_text(markdown, encoding="utf-8", newline="\n")
                markdown_name = "sampling-fieldwork"

        if kind != "questionnaire":
            images = docx_engine.validate_markdown_source(
                markdown, source_path, allowed_roots=[root, source_path.resolve().parent]
            )
            pandoc = pandoc_engine.require_pandoc()
            pandoc_version = pandoc_engine.pandoc_version(pandoc)
            math = pandoc_engine.inspect_markdown_math(source_path, pandoc)
            pandoc_source = source_path
            if toc:
                pandoc_source = temp_root / "with-toc.md"
                pandoc_source.write_text(_inject_static_toc(markdown), encoding="utf-8", newline="\n")
            resource_roots = [
                source_path.parent,
                pandoc_source.parent,
                root / "deliverables",
                root,
            ]
            with docx_engine.reference_docx_file(chosen_profile) as reference_path:
                pandoc_engine.run_pandoc_docx(
                    pandoc,
                    pandoc_source,
                    output,
                    reference_path,
                    resource_roots,
                    chosen_profile,
                    math["locations"],
                )
            docx_engine.finalize_docx_layout(output)
            if kind == "report" and rehearsal:
                docx_engine.mark_rehearsal(output)
            validation = docx_engine.validate_docx(
                output,
                expected_images=len(images),
                expected_math=math["count"],
                required_marker=docx_engine.SIMULATION_MARKER if kind == "report" and rehearsal else None,
                latex_tokens=math["latex_tokens"],
                object_name=markdown_name,
            )
            validation.update(
                {
                    "renderer": "pandoc",
                    "pandoc_version": pandoc_version,
                    "profile": chosen_profile,
                    "kind": kind,
                    "math_count_expected": math["count"],
                    "image_count_expected": len(images),
                    "toc_requested": bool(toc),
                }
            )
        content = output.read_bytes()
        return {
            "kind": kind,
            "profile": chosen_profile,
            "rehearsal": rehearsal,
            "docx_bytes": content,
            "docx_sha256": sha256_bytes(content),
            "validation": validation,
            "source_text": markdown,
            "source_name": markdown_name,
            "report_artifact": report_artifact,
            "report_model": report_model_doc,
            "plan_record": plan_record,
            "dictionary_bytes": dictionary_bytes,
            "dictionary_meta": dictionary_meta,
            "toc": bool(toc),
        }
    finally:
        workdir.cleanup()


def _provenance_for_report(model_doc: dict[str, Any]) -> dict[str, Any]:
    data_origin = model_doc["meta"]["data_origin"]
    track_name = "real" if data_origin == "real" else ("simulated" if data_origin == "simulated" else "none")
    return {
        "track": track_name,
        "origin": None if data_origin == "unknown" else data_origin,
        "chain": list(model_doc["sources"].get("provenance_chain") or []),
    }


def render_command(
    project_dir: Path,
    *,
    kind: str,
    input_value: str,
    profile: str | None = None,
    toc: bool = False,
) -> dict[str, Any]:
    """Render one deliverable kind, register artifacts and rebuild manifest v2."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    prepared = _prepare_render(root, state, kind=kind, input_value=input_value, profile=profile, toc=toc)
    docx_kind = _DOCX_KIND_BY_DOCUMENT[kind]
    rehearsal = bool(prepared["rehearsal"])
    docx_rel = _REHEARSAL_OUTPUT if kind == "report" and rehearsal else _DEFAULT_OUTPUT[kind]
    validation = dict(prepared["validation"])

    with project_lock(root, "render"):
        current = load_state(root)
        if current["revision"] != state["revision"]:
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object=str(root),
                reason="渲染期间项目状态已变化，请基于最新状态重新运行 render",
                fix=["重新运行同一 render 命令；不会使用过期状态登记产物"],
            )
        next_state = json.loads(json.dumps(current))
        run_id = new_run_id()
        release_before = next_state["release"]["status"]
        new_file_count = 1
        if kind in ("research-design", "sampling-fieldwork"):
            new_file_count = 2
        elif kind == "questionnaire":
            new_file_count = 2
        allocated = _allocate_artifact_ids(next_state, new_file_count)
        docx_id = allocated[-1]
        source_id = allocated[0] if new_file_count == 2 else None

        tracked_kinds: set[str] = {docx_kind}
        if kind == "research-design":
            tracked_kinds.add("research_design_source")
        elif kind == "sampling-fieldwork":
            tracked_kinds.add("sampling_fieldwork_source")
        elif kind == "questionnaire":
            tracked_kinds.add("questionnaire_data_dictionary")
        prior = [
            item
            for item in next_state["artifacts"]
            if item["kind"] in tracked_kinds and item["status"] in _ACTIVE
        ]
        prior_ids = [item["id"] for item in prior]
        downstream = invalidation.downstream_of(next_state, prior_ids) if prior_ids else []
        invalidatable = [
            item["id"]
            for item in next_state["artifacts"]
            if item["id"] in set(downstream) - set(prior_ids)
            and item["status"] not in _HISTORY
            and item["kind"] != "artifact_manifest"
        ]
        for item in prior:
            item["status"] = ArtifactStatus.SUPERSEDED.value
        invalidated = (
            invalidation.invalidate_artifacts(
                next_state,
                invalidatable,
                cause=f"新渲染交付物 {docx_id} 取代旧文档",
                cause_ref=docx_id,
            )
            if invalidatable
            else []
        )
        stale_reviews = invalidation.stale_reviews_for(next_state, [*prior_ids, *invalidatable])
        if prior_ids or invalidatable:
            invalidation.apply_release_fallback(next_state)

        ops: list[transaction.FileOp] = []
        registered: list[dict[str, Any]] = []
        provenance_record = {"track": "none", "origin": None, "chain": []}
        inputs: list[dict[str, str]] = []
        depends: list[str] = []
        plan_id = prepared["plan_record"]["id"] if prepared["plan_record"] else None

        if kind == "research-design":
            assert source_id is not None
            source_rel = f"artifacts/{source_id}-research_design_source.md"
            source_bytes = prepared["source_text"].encode("utf-8")
            source_sha = sha256_bytes(source_bytes)
            prior_source = next(
                (item["id"] for item in reversed(prior) if item["kind"] == "research_design_source"), None
            )
            source_record = registry.register_artifact(
                next_state,
                kind="research_design_source",
                relative_path=source_rel,
                sha256=source_sha,
                bytes_count=len(source_bytes),
                command="render",
                app_version=__version__,
                run_id=run_id,
                provenance=dict(provenance_record),
                supersedes=prior_source,
                status=ArtifactStatus.SUCCEEDED.value,
                validation={"sha256": source_sha, "source_name": prepared["source_name"]},
            )
            registered.append(source_record)
            ops.append(transaction.FileOp(target=source_rel, content=source_bytes))
            inputs = [{"ref": source_record["id"], "sha256": source_sha}]
            depends = [source_record["id"]]
        elif kind == "sampling-fieldwork":
            assert source_id is not None
            source_rel = f"artifacts/{source_id}-sampling_fieldwork_source.md"
            source_bytes = prepared["source_text"].encode("utf-8")
            source_sha = sha256_bytes(source_bytes)
            prior_source = next(
                (item["id"] for item in reversed(prior) if item["kind"] == "sampling_fieldwork_source"), None
            )
            source_record = registry.register_artifact(
                next_state,
                kind="sampling_fieldwork_source",
                relative_path=source_rel,
                sha256=source_sha,
                bytes_count=len(source_bytes),
                command="render",
                plan_id=plan_id,
                app_version=__version__,
                run_id=run_id,
                provenance=dict(provenance_record),
                supersedes=prior_source,
                status=ArtifactStatus.SUCCEEDED.value,
                validation={"sha256": source_sha, "sampling_plan_id": plan_id},
            )
            registered.append(source_record)
            ops.append(transaction.FileOp(target=source_rel, content=source_bytes))
            inputs = [{"ref": source_record["id"], "sha256": source_sha}]
            depends = [source_record["id"]]
        elif kind == "questionnaire":
            assert source_id is not None and prepared["dictionary_bytes"] is not None
            dict_rel = f"artifacts/{source_id}-questionnaire_data_dictionary.csv"
            dict_bytes = prepared["dictionary_bytes"]
            dict_sha = sha256_bytes(dict_bytes)
            prior_dict = next(
                (item["id"] for item in reversed(prior) if item["kind"] == "questionnaire_data_dictionary"), None
            )
            dict_record = registry.register_artifact(
                next_state,
                kind="questionnaire_data_dictionary",
                relative_path=dict_rel,
                sha256=dict_sha,
                bytes_count=len(dict_bytes),
                command="render",
                plan_id=plan_id,
                app_version=__version__,
                run_id=run_id,
                provenance=dict(provenance_record),
                supersedes=prior_dict,
                status=ArtifactStatus.SUCCEEDED.value,
                validation=dict(prepared["dictionary_meta"] or {}),
            )
            registered.append(dict_record)
            ops.append(transaction.FileOp(target=dict_rel, content=dict_bytes))
            inputs = [{"ref": dict_record["id"], "sha256": dict_sha}]
            depends = [dict_record["id"]]
        elif kind == "report":
            report_artifact = prepared["report_artifact"]
            report_model_doc = prepared["report_model"]
            provenance_record = _provenance_for_report(report_model_doc)
            inputs = [
                {"ref": str(item["ref"]), "sha256": str(item["sha256"])}
                for item in (report_model_doc["sources"].get("inputs") or [])
            ]
            model_id_dep = next(
                (
                    ref
                    for ref in report_artifact.get("depends_on") or []
                    if (registry.find_artifact(next_state, ref) or {}).get("kind") == "report_model"
                ),
                None,
            )
            depends = [item for item in [model_id_dep, report_artifact["id"]] if item]
            validation.update(
                {
                    "report_model_id": model_id_dep,
                    "report_source_id": report_artifact["id"],
                    "report_snapshot_sha256": report_model_doc["snapshot_sha256"],
                    "release_class": report_model_doc["meta"].get("release_class"),
                    "data_origin": report_model_doc["meta"].get("data_origin"),
                }
            )

        prior_docx = next(
            (item["id"] for item in reversed(prior) if item["kind"] == docx_kind), None
        )
        docx_record = registry.register_artifact(
            next_state,
            kind=docx_kind,
            relative_path=docx_rel,
            sha256=prepared["docx_sha256"],
            bytes_count=len(prepared["docx_bytes"]),
            command="render",
            plan_id=plan_id,
            app_version=__version__,
            run_id=run_id,
            inputs=inputs,
            depends_on=depends,
            provenance=dict(provenance_record),
            supersedes=prior_docx,
            status=ArtifactStatus.SUCCEEDED.value,
            validation=validation,
        )
        if docx_record["id"] != docx_id:
            raise RuntimeError("渲染产物标识分配不一致")
        registered.append(docx_record)
        ops.append(transaction.FileOp(target=docx_rel, content=prepared["docx_bytes"]))

        retired_primary = {
            item["id"]
            for item in next_state["artifacts"]
            if item["status"] not in _ACTIVE or item["kind"] == docx_kind
        }
        primary = [
            item_id
            for item_id in next_state["release"].get("primary_deliverable_ids") or []
            if item_id not in retired_primary and item_id not in set(prior_ids) and item_id != docx_id
        ]
        allowed_kinds = MODE_DELIVERABLES.get(str(next_state["mode"]), ())
        if docx_kind in allowed_kinds and docx_id not in primary:
            primary.append(docx_id)
        next_state["release"]["primary_deliverable_ids"] = primary
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        manifest_content, manifest_record = render_manifest.refresh_manifest(
            next_state, command="render", run_id=run_id, plan_id=plan_id
        )
        ops.append(transaction.FileOp(target="deliverables/manifest.json", content=manifest_content))

        transaction.run_transaction(
            root,
            current,
            ops,
            next_state,
            command="render",
            metadata={"kind": kind, "deliverable_id": docx_id, "manifest_artifact_id": manifest_record["id"]},
            allow_deliverable_replace=[docx_rel, "deliverables/manifest.json"],
        )

    return {
        "project_dir": str(root),
        "kind": kind,
        "profile": prepared["profile"],
        "deliverable": docx_record,
        "docx_validation": validation,
        "registered_artifacts": registered,
        "manifest_artifact": manifest_record,
        "rehearsal": rehearsal,
        "toc_requested": bool(toc),
        "superseded": prior_ids,
        "invalidated": invalidated,
        "stale_reviews": stale_reviews,
        "release_status_before": release_before,
        "release_status_after": next_state["release"]["status"],
        "layout_check_required": True,
    }


def _resolve_deliverable_artifact(root: Path, state: dict[str, Any], deliverable: str) -> dict[str, Any]:
    record: dict[str, Any] | None = None
    if deliverable.startswith("AR-"):
        record = registry.find_artifact(state, deliverable)
        if record is None:
            raise MrpError(
                ErrorCode.FILE_NOT_FOUND,
                object=deliverable,
                reason=f"未找到产物：{deliverable}",
                fix=["运行 mrp resume 查看当前有效的 DOCX 交付物 id"],
            )
    else:
        candidate = Path(deliverable)
        if candidate.is_absolute():
            try:
                relative = candidate.resolve().relative_to(root).as_posix()
            except ValueError:
                relative = ""
        else:
            relative = candidate.as_posix()
            if not (root / relative).exists() and Path(deliverable).exists():
                try:
                    relative = Path(deliverable).resolve().relative_to(root).as_posix()
                except ValueError:
                    relative = ""
        matches = [
            item
            for item in state["artifacts"]
            if item["kind"] in _DOCX_KINDS and item["path"] == relative and item["status"] in _ACTIVE
        ]
        if matches:
            record = matches[-1]
    if record is None:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(deliverable),
            reason="未找到已登记且有效的 DOCX 交付物供布局验收；请先运行 mrp render 并传入产物 id 或受管路径",
            fix=["运行 mrp render --dir <project> --kind <kind> --input <...> 后再运行 layout-check"],
        )
    if record["kind"] not in _DOCX_KINDS:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(record["id"]),
            reason=f"产物 {record['id']} 的类型是 {record['kind']}，不是 DOCX 交付物",
            fix=["传入 render 返回的交付物产物 id（research_design_docx/questionnaire_docx/sampling_fieldwork_docx/report_docx）"],
        )
    if record["status"] not in _ACTIVE:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(record["id"]),
            reason=f"交付物状态为 {record['status']}，已失效或被取代，不能通过布局验收",
            fix=["按 mrp resume 的提示重新运行 mrp render，再对新产物运行 layout-check"],
            details={"artifact_id": record["id"], "status": record["status"]},
        )
    return record


def _resolve_report_model_for_docx(root: Path, state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any] | None:
    if record["kind"] != "report_docx":
        return None
    model_id = next(
        (
            ref
            for ref in record.get("depends_on") or []
            if (registry.find_artifact(state, ref) or {}).get("kind") == "report_model"
        ),
        None,
    )
    if model_id is None:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(record["id"]),
            reason="report_docx 缺少绑定的 report_model，无法核验读者标签、单位、图注与演练标记",
            fix=["重新运行 mrp report compose 并对其 report_source 运行 mrp render"],
        )
    model_artifact = registry.find_artifact(state, model_id)
    if model_artifact is None or model_artifact["status"] not in _ACTIVE:
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(record["id"]),
            reason="report_docx 绑定的 report_model 已失效或被取代，不能完成逐页验收",
            fix=["重新运行 mrp report compose 并重新渲染报告后，再运行 layout-check"],
        )
    path = _verify_registered_file(root, model_artifact, label="report_model")
    document = _read_json(path, label="report_model")
    validate_document(document, REPORT_MODEL_SCHEMA)
    return document


def layout_check_command(project_dir: Path, *, deliverable: str) -> dict[str, Any]:
    """Convert a registered DOCX to PDF, analyse every page and record the report."""

    root = Path(project_dir).resolve()
    state = load_state(root)
    record = _resolve_deliverable_artifact(root, state, deliverable)
    docx_path = _verify_registered_file(root, record, label="DOCX 交付物")
    report_model = _resolve_report_model_for_docx(root, state, record)
    report = layout_engine.run_layout_check(
        docx_path,
        target_ref=record["id"],
        target_sha256=record["sha256"],
        report_model=report_model,
        target_path=record["path"],
    )
    report = json_safe(report)
    validate_document(report, "layout-report-v2.schema.json")
    report_bytes = (
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    report_sha = sha256_bytes(report_bytes)
    failed_checks = [item for item in report["checks"] if not item["ok"]]
    passed = bool(report["passed"])

    with project_lock(root, "layout-check"):
        current = load_state(root)
        if current["revision"] != state["revision"]:
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object=str(root),
                reason="逐页验收期间项目状态已变化，请基于最新状态重新运行 layout-check",
                fix=["重新运行同一 layout-check 命令"],
            )
        next_state = json.loads(json.dumps(current))
        run_id = new_run_id()
        report_id = next_id("artifact", [item["id"] for item in next_state["artifacts"]])
        report_rel = f"artifacts/{report_id}-layout_report.json"
        for item in next_state["artifacts"]:
            if (
                item["kind"] == "layout_report"
                and item["status"] not in _HISTORY
                and (item.get("validation") or {}).get("target_ref") == record["id"]
            ):
                item["status"] = ArtifactStatus.SUPERSEDED.value
        report_record = registry.register_artifact(
            next_state,
            kind="layout_report",
            relative_path=report_rel,
            sha256=report_sha,
            bytes_count=len(report_bytes),
            command="layout-check",
            app_version=__version__,
            run_id=run_id,
            inputs=[{"ref": record["id"], "sha256": record["sha256"]}],
            depends_on=[record["id"]],
            provenance=dict(record.get("provenance") or {"track": "none", "origin": None, "chain": []}),
            status=ArtifactStatus.SUCCEEDED.value if passed else ArtifactStatus.FAILED.value,
            validation={
                "target_ref": record["id"],
                "target_sha256": record["sha256"],
                "target_path": record["path"],
                "passed": passed,
                "tools": dict(report["tools"]),
                "failed_checks": [item["id"] for item in failed_checks],
            },
        )
        if report_record["id"] != report_id:
            raise RuntimeError("布局报告产物标识分配不一致")
        next_state["revision"] = int(next_state["revision"]) + 1
        next_state["updated_at"] = utc_now()
        manifest_content, manifest_record = render_manifest.refresh_manifest(
            next_state, command="layout-check", run_id=run_id
        )
        transaction.run_transaction(
            root,
            current,
            [
                transaction.FileOp(target=report_rel, content=report_bytes),
                transaction.FileOp(target="deliverables/manifest.json", content=manifest_content),
            ],
            next_state,
            command="layout-check",
            metadata={"layout_report_id": report_id, "target_ref": record["id"], "passed": passed},
            allow_deliverable_replace=["deliverables/manifest.json"],
        )

    if not passed:
        summary = "；".join(f"{item['id']}：{item['detail']}" for item in failed_checks[:4])
        raise MrpError(
            ErrorCode.LAYOUT_CHECK_FAILED,
            object=str(record["id"]),
            reason="逐页渲染验收未通过：" + summary,
            fix=[
                "按未通过的检查项修正文档源、参考模板或图表标签后重新运行 mrp render",
                "重新渲染会产生新的 DOCX 哈希，请对新产物重新运行 mrp layout-check",
            ],
            next_command=(
                f"mrp render --dir {root} --kind {_DOCUMENT_BY_DOCX_KIND.get(record['kind'], 'report')} "
                "--input <document-source>"
            ),
            details={
                "layout_report_id": report_id,
                "layout_report_artifact": report_record,
                "target_ref": record["id"],
                "target_sha256": record["sha256"],
                "passed": False,
                "failed_checks": failed_checks,
                "tools": report["tools"],
            },
            exit_code=ExitCode.ACCEPTANCE_FAILED,
        )
    return {
        "project_dir": str(root),
        "target": report["target"],
        "layout_report": report_record,
        "layout_report_document": report,
        "passed": True,
        "pages": report["pages"],
        "checks": report["checks"],
        "tools": report["tools"],
        "manifest_artifact": manifest_record,
    }
