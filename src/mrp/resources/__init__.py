"""Unified access layer for runtime resources (design sections 2.2 and 9.3).

Resources live inside the installed mrp.resources package and are addressed
through importlib.resources so wheels and source checkouts share one code path.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources as importlib_resources
from importlib.resources.abc import Traversable
from pathlib import Path, PurePosixPath
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError

RESOURCE_PACKAGE = "mrp.resources"
RESOURCE_CATEGORIES = ("schemas", "assets", "templates")
_IGNORED_DIR_NAMES = frozenset({"__pycache__"})
_IGNORED_FILE_NAMES = frozenset({"__init__.py"})
_IGNORED_FILE_SUFFIXES = (".pyc", ".pyo")


def resource_root() -> Traversable:
    """Return the root traversable for the embedded resource package."""

    try:
        return importlib_resources.files(RESOURCE_PACKAGE)
    except (ModuleNotFoundError, TypeError) as exc:
        raise MrpError(
            ErrorCode.RESOURCE_MISSING,
            object=RESOURCE_PACKAGE,
            reason=f"无法定位内嵌资源包 {RESOURCE_PACKAGE}：{exc}",
            fix=[
                "重新安装 market-research-pipeline 包",
                "在源码树中确认 src/mrp/resources 目录存在且完整",
                "运行 mrp doctor 检查环境与资源完整性",
            ],
            next_command="mrp doctor",
        ) from exc


def _validated_relative(relative_path: str) -> PurePosixPath:
    if not isinstance(relative_path, str) or not relative_path:
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=str(relative_path),
            reason="资源路径不能为空",
            fix=["传入像 schemas/example.schema.json 这样的相对资源路径"],
        )
    candidate = PurePosixPath(relative_path.replace("\\", "/"))
    if candidate.is_absolute() or any(part in ("", ".", "..") for part in candidate.parts):
        raise MrpError(
            ErrorCode.PATH_FORBIDDEN,
            object=relative_path,
            reason="资源路径必须是 mrp.resources 包内的相对路径，不能包含 .. 或绝对路径",
            fix=["去掉前导斜杠或 ..，改用像 schemas/example.schema.json 这样的相对路径"],
        )
    return candidate


def _resolve(relative_path: str) -> tuple[PurePosixPath, Traversable]:
    relative = _validated_relative(relative_path)
    node = resource_root()
    for part in relative.parts:
        node = node.joinpath(part)
    return relative, node


def resource_exists(relative_path: str) -> bool:
    """Return whether a resource file exists inside the package."""

    _, node = _resolve(relative_path)
    return node.is_file()


def read_resource_bytes(relative_path: str) -> bytes:
    """Read a resource file as bytes, raising a structured error when missing."""

    relative, node = _resolve(relative_path)
    object_name = f"{RESOURCE_PACKAGE}/{relative.as_posix()}"
    if not node.is_file():
        raise MrpError(
            ErrorCode.RESOURCE_MISSING,
            object=object_name,
            reason=f"内嵌资源不存在：{relative.as_posix()}",
            fix=["确认安装包完整或运行 mrp doctor 检查资源", "核对资源相对路径是否写错"],
            next_command="mrp doctor",
        )
    try:
        return node.read_bytes()
    except (FileNotFoundError, IsADirectoryError) as exc:
        raise MrpError(
            ErrorCode.RESOURCE_MISSING,
            object=object_name,
            reason=f"内嵌资源无法读取：{relative.as_posix()}（{exc}）",
            fix=["确认安装包完整或运行 mrp doctor 检查资源"],
            next_command="mrp doctor",
        ) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.RESOURCE_INVALID,
            object=object_name,
            reason=f"读取内嵌资源失败：{relative.as_posix()}（{exc}）",
            fix=["检查安装目录权限或重新安装 market-research-pipeline 包"],
            next_command="mrp doctor",
        ) from exc


def read_resource_text(relative_path: str, encoding: str = "utf-8") -> str:
    """Read a resource file as text."""

    data = read_resource_bytes(relative_path)
    relative, _ = _resolve(relative_path)
    try:
        return data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise MrpError(
            ErrorCode.RESOURCE_INVALID,
            object=f"{RESOURCE_PACKAGE}/{relative.as_posix()}",
            reason=f"内嵌资源不是有效的 {encoding} 文本：{relative.as_posix()}（{exc}）",
            fix=["确认资源文件编码为 UTF-8 或重新安装 market-research-pipeline 包"],
            next_command="mrp doctor",
        ) from exc


@contextmanager
def resource_as_file(relative_path: str) -> Iterator[Path]:
    """Expose a resource as a temporary filesystem path when a tool needs one."""

    _, node = _resolve(relative_path)
    if not node.is_file():
        relative, _ = _resolve(relative_path)
        raise MrpError(
            ErrorCode.RESOURCE_MISSING,
            object=f"{RESOURCE_PACKAGE}/{relative.as_posix()}",
            reason=f"内嵌资源不存在：{relative.as_posix()}",
            fix=["确认安装包完整或运行 mrp doctor 检查资源"],
            next_command="mrp doctor",
        )
    with importlib_resources.as_file(node) as path:
        yield path


def _collect_resource_paths(root: Traversable, prefix: tuple[str, ...] = ()) -> list[str]:
    paths: list[str] = []
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if child.is_dir():
            if child.name in _IGNORED_DIR_NAMES:
                continue
            paths.extend(_collect_resource_paths(child, (*prefix, child.name)))
            continue
        if not child.is_file():
            continue
        if child.name.startswith(".") or child.name in _IGNORED_FILE_NAMES:
            continue
        if child.name.endswith(_IGNORED_FILE_SUFFIXES):
            continue
        paths.append("/".join((*prefix, child.name)))
    return paths


def resource_inventory(*, root: Traversable | None = None) -> dict[str, Any]:
    """Return a deterministic inventory and digest of embedded resource data files."""

    base = resource_root() if root is None else root
    entries: list[dict[str, Any]] = []
    for relative in sorted(_collect_resource_paths(base)):
        data = base.joinpath(*relative.split("/")).read_bytes()
        entries.append(
            {
                "path": relative,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        )
    manifest = "".join(f"{entry['sha256']}  {entry['path']}\n" for entry in entries)
    return {
        "count": len(entries),
        "sha256": hashlib.sha256(manifest.encode("utf-8")).hexdigest(),
        "entries": entries,
    }
