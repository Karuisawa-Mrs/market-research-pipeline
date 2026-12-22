"""JSON output envelope helpers (design section 8.1)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from mrp.domain.errors import MrpError


@dataclass
class CommandResult:
    """Handler output carried into the success envelope."""

    result: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    next_actions: list[Any] = field(default_factory=list)


def success_envelope(
    command: str,
    result: dict[str, Any],
    *,
    project: str | None = None,
    state_revision: int | None = None,
    warnings: list[str] | None = None,
    next_actions: list[Any] | None = None,
) -> dict[str, Any]:
    """Build the fixed success envelope."""

    return {
        "ok": True,
        "command": command,
        "project": project,
        "state_revision": state_revision,
        "result": result,
        "warnings": list(warnings or []),
        "next_actions": list(next_actions or []),
    }


def _error_payload(error: MrpError | dict[str, Any]) -> dict[str, Any]:
    if isinstance(error, MrpError):
        return error.to_dict()
    if not isinstance(error, dict):
        raise TypeError("error must be an MrpError or a dict")
    payload: dict[str, Any] = {
        "code": str(error.get("code", "")),
        "object": str(error.get("object", "")),
        "reason": str(error.get("reason", "")),
        "fix": [str(item) for item in error.get("fix", [])],
    }
    if error.get("next_command"):
        payload["next_command"] = str(error["next_command"])
    if error.get("details") is not None:
        payload["details"] = error["details"]
    return payload


def error_envelope(error: MrpError | dict[str, Any]) -> dict[str, Any]:
    """Build the fixed failure envelope."""

    return {"ok": False, "error": _error_payload(error)}


def render_text_summary(envelope: dict[str, Any]) -> str:
    """Render the human-readable stderr summary used only by --format text."""

    if envelope.get("ok"):
        command = envelope.get("command", "command")
        result = envelope.get("result", {})
        return f"OK {command}: " + json.dumps(result, ensure_ascii=False, sort_keys=True)
    error = envelope.get("error", {})
    lines = [f"ERROR [{error.get('code', '')}] {error.get('object', '')}: {error.get('reason', '')}"]
    for action in error.get("fix", []):
        lines.append(f"  fix: {action}")
    if error.get("next_command"):
        lines.append(f"  next: {error['next_command']}")
    return "\n".join(lines)
