"""Stable process exit codes for the CLI v2 contract (design section 8.3)."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Process exit codes shared by every CLI v2 command."""

    SUCCESS = 0
    INTERNAL_ERROR = 1
    INPUT_ERROR = 2
    STATE_CONFLICT = 3
    EXECUTION_FAILED = 4
    ACCEPTANCE_FAILED = 5
    ENVIRONMENT_ERROR = 6
    INTERRUPTED = 130
