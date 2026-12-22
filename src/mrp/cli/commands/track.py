"""mrp track set and mrp track status (design section 8.2).

Setting a track verifies the dataset with the provenance gate first, so a
conflicting dataset leaves the project untouched and exits with code 3.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("track",)

NAME = "track"
HELP = "设置当前分析轨/演练轨，或查看数据轨状态"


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

    setter = actions.add_parser(
        "set", help="设置当前分析轨或演练轨", description="设置当前分析轨或演练轨"
    )
    setter.add_argument("--dir", required=True, help="项目目录")
    setter.add_argument(
        "--track", required=True, choices=["analysis", "rehearsal"], help="轨道槽位"
    )
    setter.add_argument("--dataset", required=True, help="数据集输入 id（IN-xxx）")
    setter.add_argument("--decision", required=True, help="data 门决策 id")
    setter.set_defaults(handler=_handle_set)

    status = actions.add_parser(
        "status", help="查看数据轨状态", description="查看数据轨状态"
    )
    status.add_argument("--dir", required=True, help="项目目录")
    status.set_defaults(handler=_handle_status)


def _handle_set(args: argparse.Namespace) -> CommandResult:
    result = commands.track_set_command(
        Path(args.dir),
        slot=args.track,
        dataset_input_id=args.dataset,
        decision_id=args.decision,
    )
    return CommandResult(result=result)


def _handle_status(args: argparse.Namespace) -> CommandResult:
    result = commands.track_status_command(Path(args.dir))
    return CommandResult(result=result)
