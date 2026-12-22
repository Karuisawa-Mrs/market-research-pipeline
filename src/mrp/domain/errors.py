"""Structured error objects for the CLI v2 contract (design section 8.4).

Every boundary error is rendered as an object with a stable code, a concrete
object, a Chinese reason and zero or more executable fixes. Optional
next_command and details fields are included only when supplied.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any

from mrp.domain.exit_codes import ExitCode


class ErrorCode(StrEnum):
    """Stable error codes used across commands and boundaries."""

    LEGACY_PROJECT_UNSUPPORTED = "LEGACY_PROJECT_UNSUPPORTED"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    FILE_NOT_FOUND = "FILE_NOT_FOUND"
    INVALID_JSON = "INVALID_JSON"
    SCHEMA_INVALID = "SCHEMA_INVALID"
    STATE_CONFLICT = "STATE_CONFLICT"
    QUESTIONNAIRE_INVALID = "QUESTIONNAIRE_INVALID"
    PLAN_NOT_CONFIRMED = "PLAN_NOT_CONFIRMED"
    PLAN_STALE = "PLAN_STALE"
    GATE_NOT_CONFIRMED = "GATE_NOT_CONFIRMED"
    UNKNOWN_OPEN_BLOCKS_GATE = "UNKNOWN_OPEN_BLOCKS_GATE"
    INTERVIEW_LIMIT_REACHED = "INTERVIEW_LIMIT_REACHED"
    PATH_FORBIDDEN = "PATH_FORBIDDEN"
    HASH_MISMATCH = "HASH_MISMATCH"
    PROVENANCE_TRACK_CONFLICT = "PROVENANCE_TRACK_CONFLICT"
    PROVENANCE_ROW_MARKER_INVALID = "PROVENANCE_ROW_MARKER_INVALID"
    PROVENANCE_AUDIT_MISMATCH = "PROVENANCE_AUDIT_MISMATCH"
    PROVENANCE_SIMULATION_UNVERIFIED = "PROVENANCE_SIMULATION_UNVERIFIED"
    ALL_METHODS_FAILED = "ALL_METHODS_FAILED"
    EXECUTION_PARTIAL = "EXECUTION_PARTIAL"
    FORECAST_FINAL_FIT_FAILED = "FORECAST_FINAL_FIT_FAILED"
    REPORT_TOKEN_UNRESOLVED = "REPORT_TOKEN_UNRESOLVED"
    REPORT_PLACEHOLDER = "REPORT_PLACEHOLDER"
    REPORT_NUMBER_UNTRACEABLE = "REPORT_NUMBER_UNTRACEABLE"
    RENDER_VALIDATION_FAILED = "RENDER_VALIDATION_FAILED"
    REVIEW_SUBJECT_STALE = "REVIEW_SUBJECT_STALE"
    REVIEW_BLOCKERS_OPEN = "REVIEW_BLOCKERS_OPEN"
    LIMITATION_UNDISCLOSED = "LIMITATION_UNDISCLOSED"
    LAYOUT_CHECK_FAILED = "LAYOUT_CHECK_FAILED"
    DEPENDENCY_MISSING = "DEPENDENCY_MISSING"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    RESOURCE_MISSING = "RESOURCE_MISSING"
    RESOURCE_INVALID = "RESOURCE_INVALID"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    INTERRUPTED = "INTERRUPTED"


# Default exit code per error code. Callers may override with MrpError(exit_code=...)
# when the same error code is reported by a different gate (for example compose vs
# validate/finalize reporting a placeholder).
ERROR_EXIT_CODES: dict[ErrorCode, ExitCode] = {
    ErrorCode.LEGACY_PROJECT_UNSUPPORTED: ExitCode.STATE_CONFLICT,
    ErrorCode.INVALID_ARGUMENT: ExitCode.INPUT_ERROR,
    ErrorCode.FILE_NOT_FOUND: ExitCode.INPUT_ERROR,
    ErrorCode.INVALID_JSON: ExitCode.INPUT_ERROR,
    ErrorCode.SCHEMA_INVALID: ExitCode.INPUT_ERROR,
    ErrorCode.STATE_CONFLICT: ExitCode.STATE_CONFLICT,
    ErrorCode.QUESTIONNAIRE_INVALID: ExitCode.INPUT_ERROR,
    ErrorCode.PLAN_NOT_CONFIRMED: ExitCode.STATE_CONFLICT,
    ErrorCode.PLAN_STALE: ExitCode.STATE_CONFLICT,
    ErrorCode.GATE_NOT_CONFIRMED: ExitCode.STATE_CONFLICT,
    ErrorCode.UNKNOWN_OPEN_BLOCKS_GATE: ExitCode.STATE_CONFLICT,
    ErrorCode.INTERVIEW_LIMIT_REACHED: ExitCode.STATE_CONFLICT,
    ErrorCode.PATH_FORBIDDEN: ExitCode.INPUT_ERROR,
    ErrorCode.HASH_MISMATCH: ExitCode.STATE_CONFLICT,
    ErrorCode.PROVENANCE_TRACK_CONFLICT: ExitCode.STATE_CONFLICT,
    ErrorCode.PROVENANCE_ROW_MARKER_INVALID: ExitCode.STATE_CONFLICT,
    ErrorCode.PROVENANCE_AUDIT_MISMATCH: ExitCode.STATE_CONFLICT,
    ErrorCode.PROVENANCE_SIMULATION_UNVERIFIED: ExitCode.STATE_CONFLICT,
    ErrorCode.ALL_METHODS_FAILED: ExitCode.EXECUTION_FAILED,
    ErrorCode.EXECUTION_PARTIAL: ExitCode.EXECUTION_FAILED,
    ErrorCode.FORECAST_FINAL_FIT_FAILED: ExitCode.EXECUTION_FAILED,
    ErrorCode.REPORT_TOKEN_UNRESOLVED: ExitCode.INPUT_ERROR,
    ErrorCode.REPORT_PLACEHOLDER: ExitCode.INPUT_ERROR,
    ErrorCode.REPORT_NUMBER_UNTRACEABLE: ExitCode.INPUT_ERROR,
    ErrorCode.RENDER_VALIDATION_FAILED: ExitCode.EXECUTION_FAILED,
    ErrorCode.REVIEW_SUBJECT_STALE: ExitCode.STATE_CONFLICT,
    ErrorCode.REVIEW_BLOCKERS_OPEN: ExitCode.STATE_CONFLICT,
    ErrorCode.LIMITATION_UNDISCLOSED: ExitCode.STATE_CONFLICT,
    ErrorCode.LAYOUT_CHECK_FAILED: ExitCode.ACCEPTANCE_FAILED,
    ErrorCode.DEPENDENCY_MISSING: ExitCode.ENVIRONMENT_ERROR,
    ErrorCode.PERMISSION_DENIED: ExitCode.ENVIRONMENT_ERROR,
    ErrorCode.RESOURCE_MISSING: ExitCode.ENVIRONMENT_ERROR,
    ErrorCode.RESOURCE_INVALID: ExitCode.ENVIRONMENT_ERROR,
    ErrorCode.INTERNAL_ERROR: ExitCode.INTERNAL_ERROR,
    ErrorCode.INTERRUPTED: ExitCode.INTERRUPTED,
}


def exit_code_for(code: str | ErrorCode) -> ExitCode:
    """Return the default exit code for an error code.

    Unknown codes are treated as internal contract violations instead of being
    disguised as user input errors.
    """

    if isinstance(code, ErrorCode):
        return ERROR_EXIT_CODES.get(code, ExitCode.INTERNAL_ERROR)
    try:
        return ERROR_EXIT_CODES[ErrorCode(code)]
    except ValueError:
        return ExitCode.INTERNAL_ERROR


class MrpError(Exception):
    """A boundary error carrying the fixed CLI v2 error object fields."""

    def __init__(
        self,
        code: str | ErrorCode,
        *,
        object: str,
        reason: str,
        fix: Sequence[str] | str | None = None,
        next_command: str | None = None,
        details: Mapping[str, Any] | None = None,
        exit_code: ExitCode | int | None = None,
    ) -> None:
        code_text = code.value if isinstance(code, ErrorCode) else str(code)
        if not code_text:
            raise ValueError("MrpError requires a non-empty code")
        if not isinstance(object, str) or not object:
            raise ValueError("MrpError requires a non-empty object")
        if not isinstance(reason, str) or not reason:
            raise ValueError("MrpError requires a non-empty reason")
        if fix is None:
            fixes: list[str] = []
        elif isinstance(fix, str):
            fixes = [fix]
        else:
            fixes = [str(item) for item in fix]
        self.code = code_text
        self.object = object
        self.reason = reason
        self.fix = fixes
        self.next_command = next_command
        self.details = dict(details) if details is not None else None
        if exit_code is None:
            self.exit_code = exit_code_for(code_text)
        else:
            self.exit_code = ExitCode(exit_code)
        super().__init__(self.__str__())

    def to_dict(self) -> dict[str, Any]:
        """Render the fixed error object; optional keys appear only when set."""

        payload: dict[str, Any] = {
            "code": self.code,
            "object": self.object,
            "reason": self.reason,
            "fix": list(self.fix),
        }
        if self.next_command:
            payload["next_command"] = self.next_command
        if self.details is not None:
            payload["details"] = dict(self.details)
        return payload

    def __str__(self) -> str:
        return f"[{self.code}] {self.reason} ({self.object})"
