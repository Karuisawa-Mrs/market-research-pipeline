"""mrp gate status and mrp gate confirm (design section 8.2).

The CLI layer only parses arguments and wraps the result into an envelope.
The behaviour lives in mrp.engine.commands.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("gate",)

NAME = "gate"
HELP = "列出或写入六门决策记录（决定、理由、证据哈希、依赖、确认）"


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

    status = actions.add_parser(
        "status", help="列出六门有效性概览", description="列出六门有效性概览"
    )
    status.add_argument("--dir", required=True, help="项目目录")
    status.add_argument("--gate", default=None, help="只查看指定门")
    status.set_defaults(handler=_handle_status)

    confirm = actions.add_parser(
        "confirm", help="写入一条已确认的门决策记录", description="写入一条已确认的门决策记录"
    )
    confirm.add_argument("--dir", required=True, help="项目目录")
    confirm.add_argument("--gate", required=True, help="门名称")
    confirm.add_argument("--decision-file", required=True, help="决策 JSON 文件路径")
    confirm.set_defaults(handler=_handle_confirm)


def _handle_status(args: argparse.Namespace) -> CommandResult:
    result = commands.gate_status_command(Path(args.dir), gate=args.gate)
    return CommandResult(result=result)


def _handle_confirm(args: argparse.Namespace) -> CommandResult:
    result = commands.gate_confirm_command(
        Path(args.dir),
        gate=args.gate,
        decision_file=Path(args.decision_file),
    )
    return CommandResult(result=result)
