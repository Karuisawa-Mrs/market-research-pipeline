"""Project level single writer lock (design section 3.5).

The lock prevents two processes from writing the same project at the same
time. It is created atomically with os.open(O_CREAT | O_EXCL) so that the
second writer fails instead of interleaving with the first one.

A stale lock is never taken over automatically. The holder information (pid,
host, command, timestamp) is reported so that the user can decide whether to
remove it.
"""

from __future__ import annotations

import json
import os
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError

LOCK_FILENAME = "write.lock"


def lock_path(project_dir: Path) -> Path:
    """Return the lock file path inside the transaction directory."""

    return Path(project_dir).resolve() / ".mrp" / "tx" / LOCK_FILENAME


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        except (AttributeError, OSError):
            return True
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder_state(payload: dict[str, Any] | None) -> str:
    """Classify a lock payload: ``free``, ``stale``, ``held`` or ``unknown``.

    ``stale`` means the payload names a pid on this host that no longer
    exists, which is the residue of a crashed writer. A lock from another host
    or a corrupt payload cannot be judged and stays ``unknown``.
    """

    if payload is None:
        return "free"
    if payload.get("corrupt"):
        return "unknown"
    pid = payload.get("pid")
    host = payload.get("host")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "unknown"
    if host != socket.gethostname():
        return "unknown"
    return "held" if _pid_alive(pid) else "stale"


def reclaim_stale_lock(project_dir: Path) -> dict[str, Any] | None:
    """Remove a lock whose holder is a dead local process; return its payload.

    Ordinary writers never call this: :func:`project_lock` still refuses any
    existing lock. Only the explicit crash-recovery path in ``mrp resume``
    reclaims a proven-stale lock, and it reports the reclaimed payload. A
    short-lived guard file serialises recovery attempts so one recoverer can
    never delete a fresh lock just acquired by another.
    """

    payload = read_lock(project_dir)
    if payload is None:
        return None
    if lock_holder_state(payload) != "stale":
        raise _lock_conflict(project_dir, payload)
    guard = lock_path(project_dir).with_name("recover.guard")
    try:
        handle = os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        existing = read_json_file(guard)
        if lock_holder_state(existing) == "stale":
            guard.unlink(missing_ok=True)
        raise MrpError(
            ErrorCode.STATE_CONFLICT,
            object=str(guard),
            reason="另一个恢复进程正在处理该项目的残留事务",
            fix=["稍后重新运行 mrp resume --dir <project> 查看恢复结果"],
            details={"recovery_guard": existing},
        ) from exc
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(
                {
                    "pid": os.getpid(),
                    "host": socket.gethostname(),
                    "command": "resume recover",
                    "created_at": time.time(),
                },
                stream,
                ensure_ascii=False,
            )
        current = read_lock(project_dir)
        if current is None:
            return None
        if lock_holder_state(current) != "stale":
            raise _lock_conflict(project_dir, current)
        try:
            lock_path(project_dir).unlink()
        except FileNotFoundError:
            return None
        return current
    finally:
        guard.unlink(missing_ok=True)


def read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"pid": None, "host": None, "command": None, "created_at": None, "corrupt": True}
    if not isinstance(payload, dict):
        return {"pid": None, "host": None, "command": None, "created_at": None, "corrupt": True}
    return payload


def read_lock(project_dir: Path) -> dict[str, Any] | None:
    """Return the current lock payload, or None when no lock is held."""

    path = lock_path(project_dir)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"pid": None, "host": None, "command": None, "created_at": None, "corrupt": True}
    if not isinstance(payload, dict):
        return {"pid": None, "host": None, "command": None, "created_at": None, "corrupt": True}
    return payload


def _lock_conflict(project_dir: Path, payload: dict[str, Any]) -> MrpError:
    pid = payload.get("pid")
    holder = str(payload.get("command") or "未知命令")
    alive = isinstance(pid, int) and _pid_alive(pid)
    reason = (
        "项目正在被另一个进程写入："
        + holder
        + "（pid "
        + str(pid)
        + "，"
        + "，"
        + str(payload.get("host"))
        + "）"
    )
    if not alive and pid is not None:
        reason += "；该进程已不存在，锁可能是残留"
    return MrpError(
        ErrorCode.STATE_CONFLICT,
        object=str(lock_path(project_dir)),
        reason=reason,
        fix=[
            "等待当前写操作结束后重试",
            "确认没有进程在使用该项目后，删除 " + str(lock_path(project_dir)) + " 再重试",
        ],
        details={"lock": payload},
    )


@contextmanager
def project_lock(project_dir: Path, command: str) -> Iterator[Path]:
    """Hold the single writer lock for the duration of a write command."""

    path = lock_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "command": command,
        "created_at": time.time(),
    }
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        existing = read_lock(project_dir) or {}
        raise _lock_conflict(project_dir, existing) from exc
    except OSError as exc:
        raise MrpError(
            ErrorCode.PERMISSION_DENIED,
            object=str(path),
            reason="无法创建项目写锁：" + str(exc),
            fix=["检查 .mrp/tx 目录权限后重试"],
        ) from exc
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write(chr(10))
        yield path
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
