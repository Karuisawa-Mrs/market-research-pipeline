"""Pandoc discovery, Markdown math inspection and DOCX generation (Step 9).

Every failure at the subprocess boundary is translated into a structured
``MrpError``: a missing executable is ``DEPENDENCY_MISSING`` (exit 6), while a
math/raw-TeX or DOCX conversion failure is ``RENDER_VALIDATION_FAILED``
(exit 4) so a broken render is never mistaken for a successful draft.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode
from mrp.engine.render.safety import (
    MAX_AST_JSON_BYTES,
    MAX_MARKDOWN_BYTES,
    MAX_PANDOC_DIAGNOSTIC_BYTES,
    OutputLimitExceeded,
    assert_safe_raw_nodes,
    isolated_environment,
    run_bounded_process,
    sanitize_markdown_ast,
)

RAW_TEX_FORMATS = {"tex", "latex"}
_PANDOC_PARSE_TIMEOUT = 60
_PANDOC_CONVERT_TIMEOUT = 120
_ENV_VAR = "MRP_PANDOC"
_KNOWN_CANDIDATES = (
    "C:/Program Files/Pandoc/pandoc.exe",
    "C:/Program Files (x86)/Pandoc/pandoc.exe",
    "/usr/bin/pandoc",
    "/usr/local/bin/pandoc",
    "/opt/homebrew/bin/pandoc",
    "/Applications/Pandoc.app/Contents/MacOS/pandoc",
)


def find_pandoc() -> str | None:
    """Locate the Pandoc executable without raising."""

    configured = os.environ.get(_ENV_VAR)
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
        located = shutil.which(configured)
        if located:
            return located
    located = shutil.which("pandoc")
    if located:
        return located
    for candidate in _KNOWN_CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            return str(path)
    return None


def require_pandoc() -> str:
    """Return the Pandoc path or raise ``DEPENDENCY_MISSING`` (exit 6)."""

    path = find_pandoc()
    if path is None:
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object="pandoc",
            reason="未找到 Pandoc 可执行文件，无法生成 Markdown 转 DOCX 交付物与原生 OMML 公式",
            fix=[
                "安装 Pandoc 3.1 或更高版本并确保 pandoc 在 PATH 中",
                "或设置环境变量 MRP_PANDOC 指向 pandoc 可执行文件",
                "安装后运行 mrp doctor 复查；草稿渲染已中止，项目状态未改变",
            ],
            next_command="mrp doctor",
            details={"dependency": "pandoc", "env_var": _ENV_VAR},
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        )
    return path


def _run(command: list[str], *, input_text: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object=command[0],
            reason=f"Pandoc 可执行文件不存在或无法启动：{command[0]}",
            fix=["安装 Pandoc 3.1+ 并确认 PATH 或 MRP_PANDOC 指向有效文件", "运行 mrp doctor 复查"],
            next_command="mrp doctor",
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        ) from exc
    except PermissionError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=command[0],
            reason=f"无权执行 Pandoc：{command[0]}（{exc}）",
            fix=["检查 Pandoc 可执行文件权限后重试"],
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=command[0],
            reason=f"Pandoc 执行超时（{timeout} 秒）：{' '.join(command[:2])}",
            fix=["检查源文档是否异常庞大或被其他进程占用后重试"],
            exit_code=ExitCode.EXECUTION_FAILED,
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=command[0],
            reason=f"无法执行 Pandoc：{exc}",
            fix=["检查 Pandoc 安装后重试", "运行 mrp doctor 复查依赖"],
            exit_code=ExitCode.EXECUTION_FAILED,
        ) from exc


def _run_bounded(
    command: list[str],
    *,
    input_text: str | None = None,
    timeout: int,
    cwd: Path,
    env: dict[str, str],
    max_stdout: int,
    max_stderr: int = MAX_PANDOC_DIAGNOSTIC_BYTES,
) -> subprocess.CompletedProcess[str]:
    try:
        return run_bounded_process(
            command,
            input_text=input_text,
            timeout=timeout,
            cwd=cwd,
            env=env,
            max_stdout=max_stdout,
            max_stderr=max_stderr,
        )
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object=command[0],
            reason=f"Pandoc 可执行文件不存在或无法启动：{command[0]}",
            fix=["安装 Pandoc 3.1+ 并确认 PATH 或 MRP_PANDOC 指向有效文件", "运行 mrp doctor 复查"],
            next_command="mrp doctor",
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        ) from exc
    except PermissionError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=command[0],
            reason=f"无权执行 Pandoc：{command[0]}（{exc}）",
            fix=["检查 Pandoc 可执行文件权限后重试"],
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=command[0],
            reason=f"Pandoc 执行超时（{timeout} 秒），已终止子进程",
            fix=["检查源文档是否异常庞大或被其他进程占用后重试"],
            exit_code=ExitCode.EXECUTION_FAILED,
        ) from exc
    except OutputLimitExceeded as exc:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=command[0],
            reason=f"Pandoc 输出超过资源上限：{exc.stream} 超过 {exc.limit} 字节，已终止子进程",
            fix=["缩小文档源或图片体积后重试"],
            details={"stream": exc.stream, "limit": exc.limit},
            exit_code=ExitCode.EXECUTION_FAILED,
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=command[0],
            reason=f"无法执行 Pandoc：{exc}",
            fix=["检查 Pandoc 安装后重试", "运行 mrp doctor 复查依赖"],
            exit_code=ExitCode.EXECUTION_FAILED,
        ) from exc


def pandoc_version(pandoc: str) -> str:
    """Return the first line of ``pandoc --version``."""

    completed = _run([pandoc, "--version"], timeout=20)
    lines = (completed.stdout or "").strip().splitlines()
    if completed.returncode != 0 or not lines:
        detail = (completed.stderr or completed.stdout or "").strip()[:300]
        raise MrpError(
            ErrorCode.DEPENDENCY_MISSING,
            object=str(pandoc),
            reason=f"Pandoc 版本检查失败（退出码 {completed.returncode}）：{detail or '无输出'}",
            fix=["重新安装 Pandoc 3.1 或更高版本后运行 mrp doctor 复查"],
            next_command="mrp doctor",
            exit_code=ExitCode.ENVIRONMENT_ERROR,
        )
    return lines[0].strip()


def _read_source_text(source: Path) -> str:
    try:
        with Path(source).open("rb") as handle:
            data = handle.read(MAX_MARKDOWN_BYTES + 1)
    except FileNotFoundError as exc:
        raise MrpError(
            ErrorCode.FILE_NOT_FOUND,
            object=str(source),
            reason=f"待渲染的文档源不存在：{source}",
            fix=["确认文档源路径后重试 render"],
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(source),
            reason=f"无法读取待渲染的文档源：{exc}",
            fix=["检查文件读取权限后重试"],
        ) from exc
    if len(data) > MAX_MARKDOWN_BYTES:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=str(source),
            reason=f"文档源超过资源上限：上限为 {MAX_MARKDOWN_BYTES} 字节",
            fix=["缩小 Markdown 文档源或拆分内容后重试"],
            details={"limit": MAX_MARKDOWN_BYTES},
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object=str(source),
            reason=f"待渲染的文档源不是有效的 UTF-8 文本：{exc}",
            fix=["将文档源另存为 UTF-8 后重试"],
        ) from exc


def parse_markdown_ast(pandoc: str, text: str, *, object_name: str = "markdown") -> dict[str, Any]:
    """Parse Markdown to a Pandoc JSON AST with sandboxed, bounded stdin input."""

    with tempfile.TemporaryDirectory(prefix="mrp-pandoc-parse-") as directory:
        workdir = Path(directory)
        completed = _run_bounded(
            [pandoc, "--sandbox", "--from=markdown", "--to=json"],
            input_text=text,
            timeout=_PANDOC_PARSE_TIMEOUT,
            cwd=workdir,
            env=isolated_environment(workdir),
            max_stdout=MAX_AST_JSON_BYTES,
        )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:400]
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=object_name,
            reason=f"Pandoc 无法解析文档源：{detail or '无诊断输出'}",
            fix=["修正 Markdown 语法后重新运行 render", "确认 Pandoc 版本支持 --sandbox 且 >= 3.1"],
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=object_name,
            reason="Pandoc 未返回合法的 AST JSON，无法检查公式与原始内容",
            fix=["确认 Pandoc 安装完整后重试"],
            exit_code=ExitCode.EXECUTION_FAILED,
        ) from exc
    if not isinstance(document, dict) or not isinstance(document.get("blocks"), list):
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=object_name,
            reason="Pandoc 未返回合法的 AST JSON 结构，无法检查资源引用",
            fix=["确认 Pandoc 安装完整后重试"],
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    return document


def _walk_pandoc(node: Any, math: list[str], raw_tex: list[str]) -> None:
    if isinstance(node, dict):
        node_type = node.get("t")
        content = node.get("c")
        if node_type == "Math" and isinstance(content, list) and len(content) == 2:
            math.append(str(content[1]))
        elif node_type in {"RawInline", "RawBlock"} and isinstance(content, list):
            if content and str(content[0]).lower() in RAW_TEX_FORMATS:
                raw_tex.append(str(content[1]))
        for value in node.values():
            _walk_pandoc(value, math, raw_tex)
    elif isinstance(node, list):
        for value in node:
            _walk_pandoc(value, math, raw_tex)


def inspect_markdown_math(source: Path, pandoc: str | None = None) -> dict[str, Any]:
    """Parse Markdown with Pandoc and describe its math without writing DOCX.

    Raw TeX blocks are refused because they cannot safely become native OMML.
    The returned ``latex_tokens`` feed the post-render residue check.
    """

    path = Path(source)
    source_text = _read_source_text(path)
    executable = pandoc or require_pandoc()
    document = parse_markdown_ast(executable, source_text, object_name=path.name)

    math: list[str] = []
    raw_tex: list[str] = []
    _walk_pandoc(document, math, raw_tex)
    if raw_tex:
        preview = "; ".join(item.strip().splitlines()[0] for item in raw_tex[:3])
        raise MrpError(
            ErrorCode.RENDER_VALIDATION_FAILED,
            object=path.name,
            reason="文档源包含无法安全转换的原始 TeX 块：" + preview,
            fix=[
                "删除 raw TeX（如 ```{=latex}）块，改用 Pandoc Markdown 或 $...$ / $$...$$ 数学公式",
                "重新运行 render",
            ],
            details={"source": str(path), "raw_tex_blocks": len(raw_tex)},
            exit_code=ExitCode.EXECUTION_FAILED,
        )
    assert_safe_raw_nodes(document, path.name)

    pattern = re.compile(r"\$\$(.*?)\$\$|(?<!\$)\$(?!\$)(.*?)(?<!\$)\$", re.DOTALL)
    locations: list[dict[str, Any]] = []
    for match in pattern.finditer(source_text):
        expression = next(group for group in match.groups() if group is not None)
        locations.append(
            {
                "line": source_text.count("\n", 0, match.start()) + 1,
                "expression": expression.strip(),
            }
        )
    latex_tokens = {
        token for expression in math for token in re.findall(r"\\[A-Za-z]+", expression)
    }
    return {
        "count": len(math),
        "expressions": math,
        "locations": locations,
        "latex_tokens": latex_tokens,
    }


def run_pandoc_docx(
    pandoc: str,
    source: Path,
    output: Path,
    reference_doc: Path,
    resource_roots: list[Path],
    profile: str,
    math_locations: list[dict[str, Any]],
    *,
    toc: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Convert one Markdown source to DOCX with the given reference document.

    Allowed local raster images are embedded by ``sanitize_markdown_ast`` as
    data URIs before Pandoc runs. The converter itself receives only a JSON AST
    on stdin, the trusted reference document path and its output path, under
    ``--sandbox`` in an isolated cwd/environment with bounded output and time.
    Some distro builds keep ``reference.docx`` or other DOCX data files outside
    the binary and cannot load them under ``--sandbox``; only for an explicit
    missing data-file diagnostic, retry the already-sanitized JSON AST without
    the flag. Raw untrusted Markdown is never passed to the unsandboxed
    conversion.
    """

    source = Path(source)
    output = Path(output)
    source_text = _read_source_text(source)
    document = parse_markdown_ast(pandoc, source_text, object_name=str(source))
    sanitize_markdown_ast(document, source=source, allowed_roots=resource_roots)
    payload = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mrp-pandoc-docx-") as directory:
        workdir = Path(directory)
        staged_output = workdir / "document.docx"
        command = [
            pandoc,
            "--sandbox",
            "--from=json",
            "--to=docx",
            "-o",
            str(staged_output),
            "--standalone",
            f"--reference-doc={Path(reference_doc).resolve()}",
            "-M",
            f"report-profile={profile}",
        ]
        if toc:
            command.append("--toc")
        completed = _run_bounded(
            command,
            input_text=payload,
            timeout=_PANDOC_CONVERT_TIMEOUT,
            cwd=workdir,
            env=isolated_environment(workdir),
            max_stdout=MAX_PANDOC_DIAGNOSTIC_BYTES,
            max_stderr=MAX_PANDOC_DIAGNOSTIC_BYTES,
        )
        first_stderr = completed.stderr or ""
        if (
            completed.returncode != 0
            and not staged_output.exists()
            and (
                "Could not find data file reference.docx" in first_stderr
                or "Could not find data file data/" in first_stderr
            )
        ):
            command = [part for part in command if part != "--sandbox"]
            completed = _run_bounded(
                command,
                input_text=payload,
                timeout=_PANDOC_CONVERT_TIMEOUT,
                cwd=workdir,
                env=isolated_environment(workdir),
                max_stdout=MAX_PANDOC_DIAGNOSTIC_BYTES,
                max_stderr=MAX_PANDOC_DIAGNOSTIC_BYTES,
            )
        stderr = completed.stderr or ""
        math_warning = "Could not convert TeX math" in stderr
        resource_warning = "Could not fetch resource" in stderr or "Could not find image" in stderr
        if (
            completed.returncode != 0
            or math_warning
            or resource_warning
            or not staged_output.is_file()
        ):
            message = (stderr.strip() or (completed.stdout or "").strip() or "无诊断输出")[:500]
            if math_locations:
                location_text = "; ".join(
                    f"line {item['line']}: {item['expression']}" for item in math_locations[:3]
                )
                message = f"{message}\n公式源位置：{location_text}"
            raise MrpError(
                ErrorCode.RENDER_VALIDATION_FAILED,
                object=str(source),
                reason=f"Pandoc 生成 DOCX 失败：{message}",
                fix=[
                    "检查公式是否只使用 Pandoc/Word 支持的命令；未定义宏请改为受支持的 LaTeX 子集",
                    "或修正图片引用、Markdown 语法后重新运行 render",
                ],
                details={
                    "source": str(source),
                    "returncode": completed.returncode,
                    "stderr": stderr[:1000],
                    "math_locations": list(math_locations[:10]),
                },
                exit_code=ExitCode.EXECUTION_FAILED,
            )
        shutil.copyfile(staged_output, output)
    return completed
