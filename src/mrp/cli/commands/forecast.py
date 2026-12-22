"""mrp forecast (design section 8.2).

The plan must be confirmed and bound to a valid method decision; the plan
input must be the current analysis track dataset. The engine command owns the
numeric execution, outcome aggregation and exit-code error contract.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("forecast",)

NAME = "forecast"
HELP = "按已确认预测计划回测并拟合，登记模型资格与预测结果"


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
    parser.add_argument("--plan", required=True, help="已确认的预测计划 id（PL-xxx）")
    parser.set_defaults(handler=_handle_forecast)


def _handle_forecast(args: argparse.Namespace) -> CommandResult:
    result = commands.forecast_command(Path(args.dir), plan_id=args.plan)
    return CommandResult(result=result)
