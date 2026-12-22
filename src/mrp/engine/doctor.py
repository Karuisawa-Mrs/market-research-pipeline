"""Environment, dependency, write-permission and resource diagnostics (design 9.5)."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from mrp import __version__
from mrp.domain.errors import ErrorCode, MrpError
from mrp.resources import RESOURCE_CATEGORIES, resource_inventory

MIN_PYTHON = (3, 11)
CORE_DEPENDENCIES: tuple[tuple[str, str], ...] = (
    ("jsonschema", "jsonschema"),
    ("numpy", "numpy"),
    ("pandas", "pandas"),
    ("scipy", "scipy"),
    ("statsmodels", "statsmodels"),
    ("scikit-learn", "sklearn"),
    ("matplotlib", "matplotlib"),
    ("seaborn", "seaborn"),
    ("python-docx", "docx"),
    ("openpyxl", "openpyxl"),
)
PANDOC_MIN_VERSION = (3, 1)


def _failure(
    name: str,
    object_name: str,
    reason: str,
    fix: Sequence[str],
    *,
    error_code: str = ErrorCode.DEPENDENCY_MISSING.value,
) -> dict[str, Any]:
    return {
        "name": name,
        "error_code": error_code,
        "object": object_name,
        "reason": reason,
        "fix": list(fix),
    }


def _metadata_version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _module_available(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _resolve_executable(
    env_var: str,
    names: Sequence[str],
    *,
    which: Callable[[str], str | None] | None = None,
    extra_paths: Sequence[str] = (),
) -> str | None:
    resolver = shutil.which if which is None else which
    configured = os.environ.get(env_var)
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
        located = resolver(configured)
        if located:
            return located
    for name in names:
        located = resolver(name)
        if located:
            return located
    for candidate in extra_paths:
        path = Path(candidate)
        if path.is_file():
            return str(path)
    return None


def _version_tuple(text: str) -> tuple[int, ...] | None:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not match:
        return None
    groups = [int(group) for group in match.groups() if group is not None]
    return tuple(groups)


def check_python() -> dict[str, Any]:
    version = platform.python_version()
    ok = sys.version_info >= MIN_PYTHON
    failures: list[dict[str, Any]] = []
    if not ok:
        failures.append(
            _failure(
                "python",
                "python",
                f"Python {version} 低于最低要求 {MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
                ["安装 Python 3.11 或更高版本后重新运行 mrp doctor"],
            )
        )
    return {
        "ok": ok,
        "version": version,
        "executable": sys.executable,
        "minimum": f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
        "failures": failures,
    }


def check_core_dependencies() -> dict[str, Any]:
    packages: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    for distribution, module in CORE_DEPENDENCIES:
        available = _module_available(module)
        packages[distribution] = {
            "module": module,
            "available": available,
            "version": _metadata_version(distribution),
        }
        if not available:
            failures.append(
                _failure(
                    "core_dependency",
                    f"dependency:{distribution}",
                    f"缺少核心依赖 {distribution}（模块 {module} 不可导入）",
                    [
                        f"运行 python -m pip install {distribution} 或重新安装项目依赖",
                        "安装后运行 mrp doctor 复查",
                    ],
                )
            )
    return {"ok": not failures, "packages": packages, "failures": failures}


def check_pandoc(
    *,
    which: Callable[[str], str | None] | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    path = _resolve_executable("MRP_PANDOC", ("pandoc",), which=which)
    if path is None:
        return {
            "ok": False,
            "path": None,
            "version": None,
            "failures": [
                _failure(
                    "pandoc",
                    "dependency:pandoc",
                    "未找到 Pandoc 可执行文件；Markdown 转 DOCX 与原生 OMML 公式不可用",
                    [
                        "安装 Pandoc 3.1 或更高版本并确保 pandoc 在 PATH 中（https://pandoc.org/installing.html）",
                        "或设置环境变量 MRP_PANDOC 指向 pandoc 可执行文件",
                        "安装后运行 mrp doctor 复查",
                    ],
                )
            ],
        }
    run = subprocess.run if runner is None else runner
    try:
        completed = run(
            [path, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "ok": False,
            "path": path,
            "version": None,
            "failures": [
                _failure(
                    "pandoc",
                    "dependency:pandoc",
                    f"执行 Pandoc 版本检查失败：{exc}",
                    [
                        "确认 Pandoc 可执行文件可运行",
                        "重新安装 Pandoc 3.1 或更高版本后运行 mrp doctor 复查",
                    ],
                )
            ],
        }
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        snippet = detail[0][:200] if detail else "无错误输出"
        return {
            "ok": False,
            "path": path,
            "version": None,
            "failures": [
                _failure(
                    "pandoc",
                    "dependency:pandoc",
                    f"Pandoc --version 返回非零退出码 {completed.returncode}：{snippet}",
                    ["重新安装或修复 Pandoc 后运行 mrp doctor 复查"],
                )
            ],
        }
    first_line = (completed.stdout or "").strip().splitlines()[0] if (completed.stdout or "").strip() else ""
    version_tuple = _version_tuple(first_line)
    version_text = ".".join(str(part) for part in version_tuple) if version_tuple else None
    if version_tuple is None or version_tuple < PANDOC_MIN_VERSION:
        return {
            "ok": False,
            "path": path,
            "version": version_text,
            "failures": [
                _failure(
                    "pandoc",
                    "dependency:pandoc",
                    f"Pandoc 版本不满足要求（需要 >= 3.1，检测到：{version_text or first_line or '未知'}）",
                    [
                        "升级 Pandoc 到 3.1 或更高版本后运行 mrp doctor 复查",
                    ],
                )
            ],
        }
    return {"ok": True, "path": path, "version": version_text, "failures": []}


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


def check_libreoffice(*, which: Callable[[str], str | None] | None = None) -> dict[str, Any]:
    path = _resolve_executable(
        "MRP_SOFFICE",
        ("soffice", "libreoffice"),
        which=which,
        extra_paths=_libreoffice_candidates(),
    )
    if path is None:
        return {
            "ok": False,
            "path": None,
            "version": None,
            "failures": [
                _failure(
                    "libreoffice",
                    "dependency:libreoffice",
                    "未找到 LibreOffice；可生成草稿，layout-check/finalize 不可用",
                    [
                        "安装 LibreOffice 并确保 soffice 在 PATH 中",
                        "或设置环境变量 MRP_SOFFICE 指向 soffice 可执行文件",
                        "不安装时可生成草稿，但 layout-check/finalize 不可用",
                    ],
                )
            ],
        }
    return {"ok": True, "path": path, "version": None, "failures": []}


def check_pymupdf() -> dict[str, Any]:
    module: str | None = None
    for candidate in ("fitz", "pymupdf"):
        if _module_available(candidate):
            module = candidate
            break
    version = _metadata_version("PyMuPDF") or _metadata_version("pymupdf")
    if module is None:
        return {
            "ok": False,
            "module": None,
            "version": version,
            "failures": [
                _failure(
                    "pymupdf",
                    "dependency:pymupdf",
                    "未安装 PyMuPDF；可生成草稿，layout-check/finalize 不可用",
                    [
                        "运行 python -m pip install PyMuPDF",
                        "安装后运行 mrp doctor 复查",
                    ],
                )
            ],
        }
    return {"ok": True, "module": module, "version": version, "failures": []}


def check_pyreadstat() -> dict[str, Any]:
    available = _module_available("pyreadstat")
    version = _metadata_version("pyreadstat")
    warnings: list[str] = []
    if not available:
        warnings.append(
            "未安装可选依赖 pyreadstat：读取 SPSS/SAV 文件时不可用；如需使用请运行 python -m pip install pyreadstat"
        )
    return {"ok": available, "available": available, "version": version, "warnings": warnings, "failures": []}


def _probe_write(directory: Path) -> None:
    probe = directory / f".mrp-doctor-{uuid.uuid4().hex}.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
    finally:
        if probe.exists():
            try:
                probe.unlink()
            except OSError:
                pass


def check_write_permission(project_dir: Path | None = None) -> dict[str, Any]:
    raw_target = Path(project_dir).expanduser() if project_dir is not None else Path(tempfile.gettempdir())
    # Canonicalise even absolute paths: on Windows TEMP may use an 8.3 short
    # component (RUNNER~1), while callers compare against Path.resolve().
    target = raw_target.resolve()
    if target.exists() and not target.is_dir():
        failure = _failure(
            "write_permission",
            f"path:{target}",
            f"目标路径已存在且不是目录：{target}",
            ["传入目录路径作为 --dir，或更换为新的目标目录"],
            error_code=ErrorCode.INVALID_ARGUMENT.value,
        )
        return {
            "ok": False,
            "path": str(target),
            "checked_path": str(target),
            "writable": False,
            "failures": [failure],
        }
    probe_dir = target
    while not probe_dir.exists() and probe_dir != probe_dir.parent:
        probe_dir = probe_dir.parent
    try:
        _probe_write(probe_dir)
    except OSError as exc:
        failure = _failure(
            "write_permission",
            f"path:{target}",
            f"目标目录不可写：{probe_dir}（{exc}）",
            ["选择可写的目录作为 --dir", "或调整目录权限后重新运行 mrp doctor"],
            error_code=ErrorCode.PERMISSION_DENIED.value,
        )
        return {
            "ok": False,
            "path": str(target),
            "checked_path": str(probe_dir),
            "writable": False,
            "failures": [failure],
        }
    return {
        "ok": True,
        "path": str(target),
        "checked_path": str(probe_dir),
        "writable": True,
        "failures": [],
    }


def check_resources() -> dict[str, Any]:
    try:
        inventory = resource_inventory()
    except MrpError as exc:
        return {
            "ok": False,
            "package": "mrp.resources",
            "count": None,
            "sha256": None,
            "categories": list(RESOURCE_CATEGORIES),
            "failures": [
                {
                    "name": "resources",
                    "error_code": exc.code,
                    "object": exc.object,
                    "reason": exc.reason,
                    "fix": list(exc.fix),
                }
            ],
        }
    return {
        "ok": True,
        "package": "mrp.resources",
        "count": inventory["count"],
        "sha256": inventory["sha256"],
        "categories": list(RESOURCE_CATEGORIES),
        "failures": [],
    }


def collect_doctor_report(
    project_dir: Path | None = None,
    *,
    commands: Sequence[str] = (),
) -> dict[str, Any]:
    """Run every diagnostic and return a structured report without raising."""

    python_check = check_python()
    core_check = check_core_dependencies()
    pandoc_check = check_pandoc()
    libreoffice_check = check_libreoffice()
    pymupdf_check = check_pymupdf()
    pyreadstat_check = check_pyreadstat()
    write_check = check_write_permission(project_dir)
    resources_check = check_resources()
    checks = [
        python_check,
        core_check,
        pandoc_check,
        libreoffice_check,
        pymupdf_check,
        pyreadstat_check,
        write_check,
        resources_check,
    ]
    failures = [failure for check in checks for failure in check.get("failures", [])]
    warnings = list(pyreadstat_check.get("warnings", []))
    failed_names = {failure["name"] for failure in failures}
    missing_release = failed_names & {"libreoffice", "pymupdf"}
    draft_blocking = [failure for failure in failures if failure["name"] not in {"libreoffice", "pymupdf"}]
    draft_ready = not draft_blocking
    release_ready = not failures
    notes: list[str] = []
    if missing_release:
        notes.append("缺少发布验收依赖（LibreOffice/PyMuPDF）：可生成草稿，layout-check/finalize 不可用")
    if not draft_ready:
        notes.append("核心运行环境或资源检查未通过：修复前不能可靠生成草稿或执行命令")
    return {
        "runtime_version": __version__,
        "ok": release_ready,
        "release_ready": release_ready,
        "draft_ready": draft_ready,
        "python": python_check,
        "dependencies": {
            "core": core_check["packages"],
            "external": {
                "pandoc": pandoc_check,
                "libreoffice": libreoffice_check,
                "pymupdf": pymupdf_check,
            },
            "optional": {"pyreadstat": pyreadstat_check},
        },
        "write_permission": write_check,
        "resources": resources_check,
        "commands": list(commands),
        "failures": failures,
        "warnings": warnings,
        "notes": notes,
    }


def run_doctor(
    project_dir: Path | None = None,
    *,
    commands: Sequence[str] = (),
) -> dict[str, Any]:
    """Run diagnostics and raise a structured MrpError with exit code 6/2 on failure."""

    report = collect_doctor_report(project_dir, commands=commands)
    failures = report["failures"]
    if not failures:
        return report
    primary = failures[0]
    if len(failures) == 1:
        object_name = primary["object"]
        reason = primary["reason"]
    else:
        object_name = "doctor"
        reason = f"环境检查未通过（{len(failures)} 项）：" + "；".join(item["reason"] for item in failures)
    fixes: list[str] = []
    seen: set[str] = set()
    for item in failures:
        for action in item["fix"]:
            if action not in seen:
                seen.add(action)
                fixes.append(action)
    raise MrpError(
        primary["error_code"],
        object=object_name,
        reason=reason,
        fix=fixes,
        next_command="mrp doctor",
        details={
            "failures": failures,
            "draft_ready": report["draft_ready"],
            "release_ready": report["release_ready"],
        },
    )
