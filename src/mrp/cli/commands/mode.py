"""mrp mode preview and mrp mode switch (design section 8.2).

preview computes the impact and writes nothing; switch is a controlled
transaction bound to a confirmed purpose decision.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands
from mrp.engine.state import MODES

COMMAND_NAMES: tuple[str, ...] = ("mode",)

NAME = "mode"
HELP = "预演模式切换影响，或受控切换项目模式并传播失效"


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    parser = subparsers.add_parser(
        NAME,
        help=HELP,
        description=HELP,
        parents=[common_parent],
    )
    actions = parser.add_subparsers(dest="action", metavar="<action>")

    preview = actions.add_parser(
        "preview", help="计算模式切换影响，不写任何文件", description="计算模式切换影响，不写任何文件"
    )
    preview.add_argument("--dir", required=True, help="项目目录")
    preview.add_argument("--to", required=True, choices=list(MODES), help="目标模式")
    preview.set_defaults(handler=_handle_preview)

    switch = actions.add_parser(
        "switch", help="受控切换模式并传播失效", description="受控切换模式并传播失效"
    )
    switch.add_argument("--dir", required=True, help="项目目录")
    switch.add_argument("--to", required=True, choices=list(MODES), help="目标模式")
    switch.add_argument("--decision", required=True, help="purpose 门决策 id")
    switch.set_defaults(handler=_handle_switch)


def _handle_preview(args: argparse.Namespace) -> CommandResult:
    result = commands.mode_preview_command(Path(args.dir), target_mode=args.to)
    return CommandResult(result=result)


def _handle_switch(args: argparse.Namespace) -> CommandResult:
    result = commands.mode_switch_command(
        Path(args.dir), target_mode=args.to, decision_id=args.decision
    )
    return CommandResult(result=result)
