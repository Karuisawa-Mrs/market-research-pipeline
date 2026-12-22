"""mrp inspect (design section 8.2).

The CLI layer only parses arguments; the behaviour lives in
mrp.engine.commands.data.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("inspect",)

NAME = "inspect"
HELP = "登记不可变输入并生成 data_profile，核验模拟输入的行级标记"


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
    parser.add_argument("--input", required=True, help="输入文件路径（CSV/XLSX/SAV）")
    parser.add_argument(
        "--origin",
        required=True,
        choices=["real", "simulated", "unknown"],
        help="输入来源；运行时不会替你猜来源",
    )
    parser.add_argument("--sheet", default=None, help="工作表名称或序号（Excel 输入）")
    parser.add_argument(
        "--include-value-previews",
        action="store_true",
        help="显式把每列前几个原始值写入画像；可能泄露敏感数据，仅用于可信材料",
    )
    parser.set_defaults(handler=_handle_inspect)


def _handle_inspect(args: argparse.Namespace) -> CommandResult:
    result = commands.inspect_command(
        Path(args.dir),
        input_path=Path(args.input),
        origin=args.origin,
        sheet=args.sheet,
        include_value_previews=args.include_value_previews,
    )
    return CommandResult(
        result=result,
        warnings=list(result.get("warnings", [])),
    )
