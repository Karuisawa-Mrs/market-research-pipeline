"""mrp quality (design section 8.2).

The quality plan must be confirmed. The command produces a new derived
dataset that keeps the row markers and the provenance chain, and it
propagates the invalidation to the downstream artifacts.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("quality",)

NAME = "quality"
HELP = "按已确认质量计划清洗，输出新衍生数据集与报告"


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
    parser.add_argument("--plan", required=True, help="已确认的质量计划 id（PL-xxx）")
    parser.add_argument(
        "--include-value-previews",
        action="store_true",
        help="显式把每列前几个原始值写入画像；可能泄露敏感数据，仅用于可信材料",
    )
    parser.set_defaults(handler=_handle_quality)


def _handle_quality(args: argparse.Namespace) -> CommandResult:
    result = commands.quality_command(
        Path(args.dir),
        plan_id=args.plan,
        include_value_previews=args.include_value_previews,
    )
    return CommandResult(result=result)
