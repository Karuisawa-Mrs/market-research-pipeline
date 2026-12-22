"""mrp report compose and check (Step 8, design section 8.2)."""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("report",)

NAME = "report"
HELP = "确定性报告组合层：生成报告模型、解析 token 与占位/数字溯源校验"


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

    compose = actions.add_parser(
        "compose",
        help="从当前有效结果、report-spec 与 narrative 生成 report_model 与 report_source",
        description="从当前有效结果、report-spec 与 narrative 生成 report_model 与 report_source",
    )
    compose.add_argument("--dir", required=True, help="项目目录")
    compose.add_argument("--spec", required=True, help="report-spec JSON 文件路径")
    compose.add_argument("--narrative", required=True, help="包含运行时 token 的 narrative.md 路径")
    compose.set_defaults(handler=_handle_compose)

    check = actions.add_parser(
        "check",
        help="只读验收检查已组合报告（占位、数字溯源、披露与来源完整性）",
        description="只读验收检查已组合报告（占位、数字溯源、披露与来源完整性）",
    )
    check.add_argument("--dir", required=True, help="项目目录")
    check.add_argument(
        "--report",
        default=None,
        help="待检报告源（AR-xxx 产物 id 或 Markdown 文件路径；省略则检查最新有效 report_source）",
    )
    check.add_argument(
        "--model",
        default=None,
        help="绑定校验的 report_model 产物 id（省略则使用最新有效 report_model）",
    )
    check.set_defaults(handler=_handle_check)


def _handle_compose(args: argparse.Namespace) -> CommandResult:
    result = commands.report_compose_command(
        Path(args.dir),
        spec_file=Path(args.spec),
        narrative_file=Path(args.narrative),
    )
    return CommandResult(result=result)


def _handle_check(args: argparse.Namespace) -> CommandResult:
    result = commands.report_check_command(
        Path(args.dir),
        report_ref=args.report,
        model_artifact_id=args.model,
    )
    return CommandResult(result=result)
