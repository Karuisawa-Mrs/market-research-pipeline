"""mrp plan submit, confirm and list (design section 8.2).

The CLI layer only parses arguments; the behaviour lives in mrp.engine.commands.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands
from mrp.engine.plans import PLAN_TYPES

COMMAND_NAMES: tuple[str, ...] = ("plan",)

NAME = "plan"
HELP = "提交计划做校验并版本化、确认计划绑定门决策、列出计划"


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

    submit = actions.add_parser(
        "submit", help="提交计划并版本化登记", description="提交计划并版本化登记"
    )
    submit.add_argument("--dir", required=True, help="项目目录")
    submit.add_argument("--type", required=True, choices=list(PLAN_TYPES), help="计划类型")
    submit.add_argument("--file", required=True, help="计划 JSON 文件路径")
    submit.set_defaults(handler=_handle_submit)

    confirm = actions.add_parser(
        "confirm", help="确认计划并绑定门决策", description="确认计划并绑定门决策"
    )
    confirm.add_argument("--dir", required=True, help="项目目录")
    confirm.add_argument("--plan", required=True, help="计划 id")
    confirm.add_argument("--decision", required=True, help="门决策 id")
    confirm.set_defaults(handler=_handle_confirm)

    listing = actions.add_parser(
        "list", help="列出已登记的计划", description="列出已登记的计划"
    )
    listing.add_argument("--dir", required=True, help="项目目录")
    listing.set_defaults(handler=_handle_list)


def _handle_submit(args: argparse.Namespace) -> CommandResult:
    result = commands.plan_submit_command(
        Path(args.dir), plan_type=args.type, plan_file=Path(args.file)
    )
    return CommandResult(result=result)


def _handle_confirm(args: argparse.Namespace) -> CommandResult:
    result = commands.plan_confirm_command(
        Path(args.dir), plan_id=args.plan, decision_id=args.decision
    )
    return CommandResult(result=result)


def _handle_list(args: argparse.Namespace) -> CommandResult:
    result = commands.plan_list_command(Path(args.dir))
    return CommandResult(result=result)
