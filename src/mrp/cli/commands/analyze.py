"""mrp analyze (design section 8.2).

The plan must be confirmed and bound to a valid method decision; the plan
input must be the current analysis track dataset. The engine command owns the
execution, status aggregation and exit-code error contract.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("analyze",)

NAME = "analyze"
HELP = "按已确认分析计划执行方法，登记成功/部分/失败结果"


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
    parser.add_argument("--dir", required=True, help="项目目录")
    parser.add_argument("--plan", required=True, help="已确认的分析计划 id（PL-xxx）")
    parser.set_defaults(handler=_handle_analyze)


def _handle_analyze(args: argparse.Namespace) -> CommandResult:
    result = commands.analyze_command(Path(args.dir), plan_id=args.plan)
    return CommandResult(result=result)
