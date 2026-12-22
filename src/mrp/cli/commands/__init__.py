"""Registry of CLI v2 subcommands.

Design section 8.2 fixes the command surface. Step 3 implemented the
behaviour of init, resume and validate but deliberately deferred the CLI
registration, because the Step 1 assertion on the doctor report command list
had to stay untouched. Step 4 performs that registration.

Each module in COMMAND_MODULES registers one or more top level commands.
The module attribute COMMAND_NAMES lists the command names it owns, so that
the doctor report can name every command the runtime provides.

Step 5 registers the four data commands: inspect, track, quality and
simulate. They own the data track provenance gate.
"""

from __future__ import annotations

import argparse
from types import ModuleType

from mrp.cli.commands import (
    analyze,
    doctor,
    finalize,
    fixture,
    forecast,
    gate,
    inspect,
    mode,
    plan,
    project_cmds,
    quality,
    render,
    report,
    review,
    simulate,
    track,
    unknown,
)

COMMAND_MODULES: tuple[ModuleType, ...] = (
    doctor,
    project_cmds,
    gate,
    unknown,
    plan,
    mode,
    inspect,
    track,
    quality,
    simulate,
    analyze,
    forecast,
    review,
    report,
    render,
    finalize,
    fixture,
)


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    """Register every command module on the subparser group."""

    for module in COMMAND_MODULES:
        module.register(subparsers, common_parent)


def command_names() -> list[str]:
    """Return the canonical names of all registered commands."""

    names: list[str] = []
    for module in COMMAND_MODULES:
        names.extend(module.COMMAND_NAMES)
    return names
