"""mrp finalize (design section 8.2): validate release closure and finalize."""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("finalize",)


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    parser = subparsers.add_parser(
        "finalize",
        help="校验发布门、评审证据链、限制披露、布局报告与 manifest，并将状态迁移为 finalized",
        description="所有检查通过后以单个事务迁移为 finalized 并刷新 manifest；失败零变更",
        parents=[common_parent],
    )
    parser.add_argument("--dir", required=True, help="项目目录")
    parser.add_argument("--decision", required=True, help="当前有效的 release 门决策 id（D-xxx）")
    parser.set_defaults(handler=_handle_finalize)


def _handle_finalize(args: argparse.Namespace) -> CommandResult:
    result = commands.finalize_command(Path(args.dir), decision_id=args.decision)
    return CommandResult(result=result)
