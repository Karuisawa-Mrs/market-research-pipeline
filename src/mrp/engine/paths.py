"""Path protection primitives for the v2 engine (design section 3.5).

fix-batch1 shipped three primitives in scripts/mrp_core/guardrails.py:
assert_output_not_overwriting protected registered inputs,
assert_existing_output_allowed refused to overwrite unregistered existing
files, and write_csv_atomic performed a single file atomic write. This
module keeps those semantics, converts the errors into the v2 structured error
contract, and extends the checks to the whole project tree:

* outputs must stay inside the project root;
* outputs must not equal or contain a registered input, plan or artifact;
* outputs must not live in the system temporary directory, the skill install
  directory or the repository root;
* symbolic links must not escape the project root;
* bundle output may not be the repository root or one of its ancestors.

The bundle rule lives here so that Step 10 reuses one implementation instead of
copying the check into the packaging script.
"""

from __future__ import annotations

import os
import sys
import tempfile
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError


def _normalize(path: Path) -> Path:
    return Path(path).expanduser()


def resolved(path: Path) -> Path:
    """Return the fully resolved absolute form of a path.

    Path.resolve is used on every component so that a/../b and symlink
    aliases collapse to the same target before any comparison.
    """

    return _normalize(path).resolve()


def is_relative_to(child: Path, parent: Path) -> bool:
    """Return whether child is parent itself or lives under parent."""

    try:
        resolved(child).relative_to(resolved(parent))
    except ValueError:
        return False
    return True


def _forbidden(
    object_name: str,
    reason: str,
    fix: Iterable[str],
    *,
    details: dict[str, Any] | None = None,
) -> MrpError:
    return MrpError(
        ErrorCode.PATH_FORBIDDEN,
        object=object_name,
        reason=reason,
        fix=list(fix),
        details=details,
    )


def assert_output_not_overwriting(
    output_path: Path,
    protected_paths: Iterable[Path],
    context: str,
) -> None:
    """Reject an output path that equals a protected input path.

    The comparison happens on resolved paths so a relative alias such as
    nested/../data.csv is caught as well.
    """

    target = resolved(output_path)
    for protected in protected_paths:
        if target == resolved(protected):
            raise _forbidden(
                str(target),
                context + " 输出路径覆盖了已登记的受保护文件：" + str(target),
                [
                    "改用新的输出路径（例如 artifacts/ 下的版本化路径）",
                    "不要覆盖已登记的输入、已确认计划或已登记产物",
                ],
                details={"protected": str(resolved(protected))},
            )


def assert_existing_output_allowed(
    output_path: Path,
    registered_simulated_paths: Iterable[Path],
    context: str,
) -> None:
    """Reject overwriting an existing file that is not a registered output."""

    target = resolved(output_path)
    allowed = {resolved(path) for path in registered_simulated_paths}
    if target.exists() and target not in allowed:
        raise _forbidden(
            str(target),
            context + " 输出会覆盖一个未登记为模拟数据的既有文件：" + str(target),
            [
                "改用新的输出路径，或先登记该文件再重试",
                "若确实要替换交付视图，请通过事务引擎的受控 op 执行",
            ],
            details={"existing": str(target)},
        )


def assert_inside_project(
    output_path: Path,
    project_root: Path,
    context: str,
) -> None:
    """Reject an output path that leaves the project root."""

    root = resolved(project_root)
    target = resolved(output_path)
    if target == root:
        raise _forbidden(
            str(target),
            context + " 输出路径不能是项目根目录本身：" + str(target),
            ["输出到项目内的具体子目录，例如 artifacts/ 或 deliverables/"],
        )
    if not is_relative_to(target, root):
        raise _forbidden(
            str(target),
            context + " 输出路径越出项目根目录：" + str(target) + "（项目根：" + str(root) + "）",
            [
                "把输出路径改到项目目录内",
                "如需写到项目外，先在项目外的草稿区生成再由受管命令登记",
            ],
            details={"project_root": str(root)},
        )


def assert_no_symlink_escape(
    output_path: Path,
    project_root: Path,
    context: str,
) -> None:
    """Reject an output path whose existing ancestors escape through a symlink."""

    root = resolved(project_root)
    target = _normalize(output_path)
    if not target.is_absolute():
        target = (root / target).resolve()
    current = target
    while True:
        if current.exists() and current.is_symlink():
            link_target = resolved(current)
            if not is_relative_to(link_target, root):
                raise _forbidden(
                    str(target),
                    context + " 输出路径经符号链接越出项目根目录：" + str(target),
                    [
                        "去掉越界的符号链接，或改用项目内的真实目录",
                        "确认项目内没有指向项目外的链接目录",
                    ],
                    details={"symlink": str(current), "project_root": str(root)},
                )
        if current.parent == current:
            break
        current = current.parent


def assert_not_protected_directory(
    output_path: Path,
    context: str,
    *,
    extra_forbidden: Iterable[Path] = (),
    project_root: Path | None = None,
) -> None:
    """Reject outputs written into system or skill installation directories.

    A protected directory does not apply when the project itself lives
    inside it. A project created under the system temporary directory is a
    legitimate project, and the rule exists to keep an output out of a
    system location, not to refuse a project that was placed there.
    """

    target = resolved(output_path)
    forbidden: list[Path] = [
        Path(tempfile.gettempdir()).resolve(),
        Path(sys.prefix).resolve(),
    ]
    for candidate in extra_forbidden:
        forbidden.append(resolved(candidate))
    root = resolved(project_root) if project_root is not None else None
    for directory in forbidden:
        if not is_relative_to(target, directory) or target == directory:
            continue
        if root is not None and is_relative_to(root, directory):
            continue
        raise _forbidden(
            str(target),
            context + " 输出路径位于受保护目录内：" + str(target),
            [
                "把输出改到项目目录内",
                "不要写入系统临时目录、Python 安装目录或技能安装目录",
            ],
            details={"protected_directory": str(directory)},
        )


def assert_not_overlapping(
    output_path: Path,
    protected_paths: Iterable[Path],
    context: str,
) -> None:
    """Reject an output that contains a protected path or is contained by one.

    A directory output that contains a registered input would let a later write
    delete or replace that input, so containment is checked in both directions.
    """

    target = resolved(output_path)
    for protected in protected_paths:
        other = resolved(protected)
        if target == other:
            continue
        if is_relative_to(other, target):
            raise _forbidden(
                str(target),
                context + " 输出目录包含已登记的受保护文件：" + str(target),
                [
                    "改用不包含受保护文件的输出目录",
                    "已登记的输入、计划与产物不得被输出目录覆盖",
                ],
                details={"protected": str(other)},
            )
        if is_relative_to(target, other):
            raise _forbidden(
                str(target),
                context + " 输出路径位于已登记的受保护文件内部：" + str(target),
                [
                    "改用与已登记文件并列的输出路径",
                    "不要把输出写进已登记输入或产物内部",
                ],
                details={"protected": str(other)},
            )


def assert_bundle_output_safe(
    output_path: Path,
    repository_root: Path,
    context: str = "bundle 构建",
) -> None:
    """Reject a bundle output that is the repository root or one of its ancestors."""

    root = resolved(repository_root)
    target = resolved(output_path)
    if target == root or target in root.parents:
        raise _forbidden(
            str(target),
            context + " 输出目录不能是仓库根目录或其祖先：" + str(target),
            [
                "把 bundle 输出目录改到仓库之外",
                "不要覆盖仓库根目录或其上级目录",
            ],
            details={"repository_root": str(root)},
        )


def assert_bundle_marker(
    output_path: Path,
    marker_name: str = "bundle-manifest.json",
    context: str = "bundle 构建",
) -> None:
    """Reject replacing an existing directory that is not a tool owned bundle."""

    target = resolved(output_path)
    if not target.exists():
        return
    if not target.is_dir():
        raise _forbidden(
            str(target),
            context + " 输出路径已存在且不是目录：" + str(target),
            ["改用一个新的目录名作为输出位置"],
        )
    if not (target / marker_name).exists():
        raise _forbidden(
            str(target),
            context + " 拒绝替换不是本工具生成的目录：" + str(target),
            [
                "改用一个新的输出目录",
                "确认目标目录中没有需要保留的用户数据",
            ],
            details={"marker": marker_name},
        )


def assert_no_dangerous_relative(relative_path: str, context: str) -> None:
    """Reject a relative path that escapes its base through a parent segment."""

    normalized = relative_path.replace(chr(92), "/")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise _forbidden(
            relative_path,
            context + " 路径包含越界的父级片段：" + relative_path,
            ["使用项目内的相对路径，例如 artifacts/result.json"],
        )


def _write_failure(target: Path, exc: OSError) -> MrpError:
    permission = isinstance(exc, PermissionError)
    return MrpError(
        ErrorCode.PERMISSION_DENIED,
        object=str(target),
        reason=(
            "没有权限写入文件：" + str(target) + "（" + str(exc) + "）"
            if permission
            else "写入文件失败：" + str(target) + "（" + str(exc) + "）"
        ),
        fix=[
            "检查目标文件或目录的写权限、是否为只读或正被其他程序占用",
            "关闭占用该文件的程序，或改用以可写目录为根的项目路径后重试",
            "原始文件保持不变；不要通过强制覆盖绕过权限保护",
        ],
        details={"path": str(target), "errno": exc.errno},
    )


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write a file atomically: same directory temporary file plus os.replace."""

    target = Path(path)
    temporary: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name("." + target.name + ".tmp-" + uuid.uuid4().hex)
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except OSError as exc:
        raise _write_failure(target, exc) from exc
    finally:
        if temporary is not None and temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def write_text_atomic(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Write a text file atomically."""

    write_bytes_atomic(path, text.encode(encoding))


def write_csv_atomic(path: Path, frame: Any) -> None:
    """Write a dataframe to CSV atomically (fix-batch1 primitive, kept)."""

    target = Path(path)
    temporary: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name("." + target.name + ".tmp-" + uuid.uuid4().hex)
        frame.to_csv(temporary, index=False, encoding="utf-8", lineterminator="\n")
        os.replace(temporary, target)
    except OSError as exc:
        raise _write_failure(target, exc) from exc
    finally:
        if temporary is not None and temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass
