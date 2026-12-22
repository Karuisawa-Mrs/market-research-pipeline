"""CLI v2 entry point: argument parsing, JSON envelope, exit codes, error boundaries."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import time
import traceback
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, TextIO

from mrp import __version__
from mrp.cli import commands as command_registry
from mrp.cli.envelope import (
    CommandResult,
    error_envelope,
    render_text_summary,
    success_envelope,
)
from mrp.domain.errors import ErrorCode, ExitCode, MrpError


class _ArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that reports usage errors through the structured error contract."""

    def error(self, message: str) -> NoReturn:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="cli",
            reason=f"命令行参数错误：{message}",
            fix=["检查命令与参数拼写，运行 mrp --help 查看可用命令与参数"],
            next_command="mrp --help",
        )


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--format",
        dest="format",
        choices=("json", "text"),
        default=argparse.SUPPRESS,
        help="输出格式：json（默认）或 text（text 仅在 stderr 增加可读摘要，不改变退出码）",
    )
    parser = _ArgumentParser(
        prog="mrp",
        description="market-research-pipeline v2 runtime",
    )
    parser.add_argument("--version", action="store_true", help="输出版本 JSON 信封并退出")
    parser.add_argument(
        "--format",
        dest="format",
        choices=("json", "text"),
        default="json",
        help="输出格式：json（默认）或 text（text 仅在 stderr 增加可读摘要，不改变退出码）",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    command_registry.register(subparsers, common)
    return parser


_LOG_DIR_ENV = "MRP_LOG_DIR"
_LOG_FILE_RE = re.compile(r"^mrp-internal-\d{8}T\d{6}Z-\d+-[0-9a-f]{8}\.log$")
_LOG_MAX_FILES = 20
_LOG_MAX_FILE_BYTES = 1024 * 1024
_LOG_MAX_TOTAL_BYTES = 8 * 1024 * 1024
_LOG_RETENTION_SECONDS = 14 * 24 * 60 * 60
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_FRAME_PATH_RE = re.compile(r'(?m)^(\s*File ")([^"\r\n]+)("[^\r\n]*)$')
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|client[_-]?secret|"
    r"secret|password|passwd|authorization|cookie|credential|token)\b(\s*[:=]\s*)([^\s,;]+)"
)
_AUTHORIZATION_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{6,}")
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}(?![A-Za-z0-9.-])"
)
_QUOTED_PATH_RE = re.compile(r"""(?P<quote>["'])(?:[A-Za-z]:[\\/]|/|\\\\)[^"'\r\n]*(?P=quote)""")
_UNC_PATH_RE = re.compile(r"(?<![A-Za-z0-9])\\\\[^\\\s\"'<>|]+\\[^\s\"'<>|,;]+")
_WINDOWS_PATH_RE = re.compile(r"(?i)(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'<>|,;]+")
_POSIX_PATH_RE = re.compile(r"""(?<![A-Za-z0-9._:/-])/[^\s"'<>|,;]+""")


def _per_user_log_dir() -> Path:
    override = os.environ.get(_LOG_DIR_ENV)
    if override:
        candidate = Path(override).expanduser()
        if not candidate.is_absolute():
            raise OSError("MRP_LOG_DIR must be an absolute path")
        return candidate
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "mrp" / "logs"
        profile = os.environ.get("USERPROFILE")
        base = Path(profile) if profile else Path.home()
        return base / "AppData" / "Local" / "mrp" / "logs"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "mrp"
    state_home = os.environ.get("XDG_STATE_HOME")
    if state_home:
        base = Path(state_home).expanduser()
        if base.is_absolute():
            return base / "mrp" / "logs"
    return Path.home() / ".local" / "state" / "mrp" / "logs"


def _private_log_dir() -> Path | None:
    """Create the per-user log directory with owner-only access where supported."""

    try:
        log_dir = _per_user_log_dir()
        log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    except (OSError, ValueError):
        return None
    try:
        info = os.lstat(log_dir)
    except OSError:
        return None
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG
    ):
        return None
    if os.name == "nt":
        try:
            os.chmod(log_dir, 0o700)
        except OSError:
            pass
        return log_dir
    try:
        descriptor = os.open(
            log_dir,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
    except OSError:
        return None
    try:
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISDIR(opened.st_mode)
            or opened.st_uid != os.geteuid()
            or opened.st_ino != info.st_ino
            or opened.st_dev != info.st_dev
        ):
            return None
        os.fchmod(descriptor, 0o700)
    except OSError:
        return None
    finally:
        os.close(descriptor)
    return log_dir


def _redact_argument(argv: Sequence[str]) -> list[str]:
    redacted: list[str] = []
    for raw in argv:
        text = str(raw)
        if text.startswith("-"):
            name = text.split("=", 1)[0]
            if re.fullmatch(r"--?[A-Za-z][A-Za-z0-9-]*", name):
                redacted.append(name + "=<redacted>" if "=" in text else name)
                continue
        redacted.append("<redacted-argument>")
    return redacted


def _sensitive_argument_values(argv: Sequence[str]) -> list[str]:
    arguments = [str(raw) for raw in argv]
    values: set[str] = set()
    for index, argument in enumerate(arguments):
        if not argument.startswith("-"):
            continue
        if "=" in argument:
            value = argument.split("=", 1)[1]
        elif index + 1 < len(arguments) and not arguments[index + 1].startswith("-"):
            value = arguments[index + 1]
        else:
            continue
        if len(value) >= 3:
            values.add(value)
    return sorted(values, key=len, reverse=True)


def _strip_frame_directories(formatted: str) -> str:
    def replace(match: re.Match[str]) -> str:
        filename = match.group(2).replace("\\", "/").rsplit("/", 1)[-1]
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", filename):
            filename = "<module>"
        return match.group(1) + filename + match.group(3)

    return _FRAME_PATH_RE.sub(replace, formatted)


def _redact_diagnostic_text(text: str, argv: Sequence[str]) -> str:
    for value in _sensitive_argument_values(argv):
        text = text.replace(value, "<redacted>")
    text = _AUTHORIZATION_RE.sub(lambda match: match.group(1) + " <redacted>", text)
    text = _SECRET_ASSIGNMENT_RE.sub(lambda match: match.group(1) + match.group(2) + "<redacted>", text)
    text = _EMAIL_RE.sub("<redacted-email>", text)
    # Quoted paths first so spaces inside a quoted path are removed with it.
    text = _QUOTED_PATH_RE.sub("<redacted-path>", text)
    text = _UNC_PATH_RE.sub("<redacted-path>", text)
    text = _WINDOWS_PATH_RE.sub("<redacted-path>", text)
    return _POSIX_PATH_RE.sub("<redacted-path>", text)


def _redacted_exception_body(exc: BaseException, argv: Sequence[str]) -> str:
    formatted = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return _redact_diagnostic_text(_strip_frame_directories(formatted), argv)


def _prune_internal_logs(log_dir: Path, keep_name: str) -> None:
    """Retain at most a bounded number, total size and age of MRP diagnostic logs."""

    now = time.time()
    candidates: list[tuple[str, Path, float, int]] = []
    try:
        with os.scandir(log_dir) as entries:
            raw_entries = list(entries)
    except OSError:
        return
    for entry in raw_entries:
        if not _LOG_FILE_RE.fullmatch(entry.name):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG:
            continue
        candidates.append((entry.name, Path(entry.path), info.st_mtime, info.st_size))
    candidates.sort(key=lambda item: item[2], reverse=True)
    kept = 1 if any(item[0] == keep_name for item in candidates) else 0
    total = sum(item[3] for item in candidates if item[0] == keep_name) if kept else 0
    for name, path, modified, size in candidates:
        if name == keep_name:
            continue
        expired = now - modified > _LOG_RETENTION_SECONDS
        if expired or kept >= _LOG_MAX_FILES or total + size > _LOG_MAX_TOTAL_BYTES:
            try:
                os.unlink(path)
            except OSError:
                pass
            continue
        kept += 1
        total += size


def write_internal_error_log(argv: Sequence[str], exc: BaseException) -> Path | None:
    """Write a redacted, size-bounded diagnostic under the current user's log directory."""

    log_dir = _private_log_dir()
    if log_dir is None:
        return None
    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    path = log_dir / f"mrp-internal-{stamp}-{os.getpid()}-{uuid.uuid4().hex[:8]}.log"
    try:
        header = [
            f"mrp version: {__version__}",
            f"timestamp: {now.isoformat()}",
            f"argv: {json.dumps(_redact_argument(argv), ensure_ascii=False)}",
            "",
        ]
        payload = ("\n".join(header) + _redacted_exception_body(exc, argv)).encode("utf-8")
    except Exception:  # noqa: BLE001 - diagnostics must never mask the original error
        return None
    suffix = b"\n[diagnostic truncated]\n"
    if len(payload) > _LOG_MAX_FILE_BYTES:
        payload = payload[: _LOG_MAX_FILE_BYTES - len(suffix)].decode("utf-8", "ignore").encode("utf-8") + suffix
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    created = False
    descriptor: int | None = None
    try:
        descriptor = os.open(path, flags, 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            stream.write(payload)
            stream.flush()
        try:
            os.chmod(path, 0o600)
        except OSError:
            if os.name != "nt":
                raise
        _prune_internal_logs(log_dir, path.name)
        return path
    except OSError:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if created:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        return None


def _emit(
    envelope: dict[str, Any],
    fmt: str,
    *,
    stdout: TextIO,
    stderr: TextIO,
) -> None:
    stdout.write(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n")
    stdout.flush()
    if fmt == "text":
        stderr.write(render_text_summary(envelope) + "\n")
        stderr.flush()


def _dispatch(args: argparse.Namespace) -> CommandResult:
    handler = getattr(args, "handler", None)
    if handler is None:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="command",
            reason="缺少子命令",
            fix=["运行 mrp --help 查看可用命令", "例如运行 mrp doctor 检查运行环境"],
            next_command="mrp doctor",
        )
    outcome = handler(args)
    if isinstance(outcome, CommandResult):
        return outcome
    if isinstance(outcome, dict):
        return CommandResult(result=outcome)
    raise TypeError(f"Command handler returned unsupported result type: {type(outcome).__name__}")


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the CLI and return the process exit code."""

    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    args_list = list(sys.argv[1:] if argv is None else argv)
    fmt = "json"
    try:
        parser = build_parser()
        args = parser.parse_args(args_list)
        fmt = getattr(args, "format", "json") or "json"
        if getattr(args, "version", False):
            envelope = success_envelope("version", {"version": __version__})
            _emit(envelope, fmt, stdout=out, stderr=err)
            return int(ExitCode.SUCCESS)
        outcome = _dispatch(args)
        project = getattr(args, "dir", None)
        envelope = success_envelope(
            args.command,
            outcome.result,
            project=str(project) if project else None,
            state_revision=None,
            warnings=outcome.warnings,
            next_actions=outcome.next_actions,
        )
        _emit(envelope, fmt, stdout=out, stderr=err)
        return int(ExitCode.SUCCESS)
    except MrpError as exc:
        _emit(error_envelope(exc), fmt, stdout=out, stderr=err)
        return int(exc.exit_code)
    except KeyboardInterrupt:
        interrupted = MrpError(
            ErrorCode.INTERRUPTED,
            object="cli",
            reason="用户中断，命令已取消",
            fix=["确认项目状态未被修改后重新运行命令"],
            exit_code=ExitCode.INTERRUPTED,
        )
        _emit(error_envelope(interrupted), fmt, stdout=out, stderr=err)
        return int(ExitCode.INTERRUPTED)
    except Exception as exc:  # noqa: BLE001 - boundary converts unexpected bugs to INTERNAL_ERROR
        log_path = write_internal_error_log(args_list, exc)
        location = f"诊断日志已写入 {log_path}" if log_path else "诊断日志写入失败"
        try:
            exception_detail = _redact_diagnostic_text(str(exc), args_list)
        except Exception:  # noqa: BLE001 - preserve the internal-error envelope
            exception_detail = "<unavailable>"
        internal = MrpError(
            ErrorCode.INTERNAL_ERROR,
            object="cli",
            reason=f"内部错误（{type(exc).__name__}）：{exception_detail}；{location}",
            fix=[
                "保留诊断日志并向维护者报告该问题",
                "不要手动修改项目状态；修复后重新运行同一命令",
            ],
            details={
                "log_path": str(log_path) if log_path else None,
                "exception": type(exc).__name__,
            },
            exit_code=ExitCode.INTERNAL_ERROR,
        )
        envelope = error_envelope(internal)
        _emit(envelope, fmt, stdout=out, stderr=err)
        if log_path is not None:
            err.write(f"mrp: internal error log: {log_path}\n")
            err.flush()
        return int(ExitCode.INTERNAL_ERROR)
