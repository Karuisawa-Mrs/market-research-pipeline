"""mrp simulate (design section 8.2).

The simulation plan must be confirmed and must carry both ratio families:
the coverage ratio and the key distribution proportions. The command never
overwrites a real input.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("simulate",)

NAME = "simulate"
HELP = "按已确认模拟计划生成确定性数据、审计与分布表"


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
    parser.add_argument("--plan", required=True, help="已确认的模拟计划 id（PL-xxx）")
    parser.set_defaults(handler=_handle_simulate)


def _handle_simulate(args: argparse.Namespace) -> CommandResult:
    result = commands.simulate_command(Path(args.dir), plan_id=args.plan)
    return CommandResult(result=result)
