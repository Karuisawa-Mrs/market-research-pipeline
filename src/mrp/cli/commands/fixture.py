"""mrp fixture (design section 8.2): deterministic acceptance projects."""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("fixture",)


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    parser = subparsers.add_parser(
        "fixture",
        help="确定性生成 v2 验收夹具（通过引擎命令端到端；仅开发/验收用）",
        description="在全新的项目目录中按固定主题和种子执行完整 v2 流程，生成 finalized 验收项目",
        parents=[common_parent],
    )
    parser.add_argument("--kind", required=True, choices=("survey", "forecast"), help="夹具类型")
    parser.add_argument("--dir", required=True, help="新的项目目录（必须不存在或为空）")
    parser.set_defaults(handler=_handle_fixture)


def _handle_fixture(args: argparse.Namespace) -> CommandResult:
    result = commands.fixture_command(args.kind, Path(args.dir))
    return CommandResult(result=result)
