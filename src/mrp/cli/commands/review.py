"""mrp review submit, revise, recheck, status and limitation-add (design section 8.2)."""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("review",)

NAME = "review"
HELP = "评审证据链：提交初审、记录修订、提交复核、查看状态与登记限制项"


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
        "submit",
        help="提交初审并绑定当前主体快照",
        description="提交初审并绑定当前主体快照",
    )
    submit.add_argument("--dir", required=True, help="项目目录")
    submit.add_argument("--file", required=True, help="评审 findings JSON 文件路径")
    submit.add_argument(
        "--subject",
        default="primary",
        help="被审主体：primary 或逗号分隔的 AR-xxx 产物 id",
    )
    submit.set_defaults(handler=_handle_submit)

    revise = actions.add_parser(
        "revise",
        help="记录修订证据与 accepted_limitation 三要素",
        description="记录修订证据与 accepted_limitation 三要素",
    )
    revise.add_argument("--dir", required=True, help="项目目录")
    revise.add_argument("--file", required=True, help="修订 revision JSON 文件路径")
    revise.set_defaults(handler=_handle_revise)

    recheck = actions.add_parser(
        "recheck",
        help="提交复核（允许新 ID；新阻塞触发 reopened）",
        description="提交复核（允许新 ID；新阻塞触发 reopened）",
    )
    recheck.add_argument("--dir", required=True, help="项目目录")
    recheck.add_argument("--file", required=True, help="复核 findings JSON 文件路径")
    recheck.add_argument(
        "--subject",
        default="primary",
        help="被审主体：primary 或逗号分隔的 AR-xxx 产物 id",
    )
    recheck.set_defaults(handler=_handle_recheck)

    status = actions.add_parser(
        "status",
        help="只读查看评审状态、stale 检测与定稿阻塞重算",
        description="只读查看评审状态、stale 检测与定稿阻塞重算",
    )
    status.add_argument("--dir", required=True, help="项目目录")
    status.set_defaults(handler=_handle_status)

    limitation = actions.add_parser(
        "limitation-add",
        help="登记 active 限制项供 accepted_limitation 与报告披露引用",
        description="登记 active 限制项供 accepted_limitation 与报告披露引用",
    )
    limitation.add_argument("--dir", required=True, help="项目目录")
    limitation.add_argument("--text", required=True, help="限制说明文本")
    limitation.add_argument("--decision", default=None, help="关联的用户决策 id（可选）")
    limitation.add_argument("--issue", default=None, help="来源发现项 id（可选）")
    limitation.add_argument(
        "--disclosed-in",
        action="append",
        default=[],
        help="已披露该限制项的产物 id（可重复）",
    )
    limitation.set_defaults(handler=_handle_limitation_add)


def _handle_submit(args: argparse.Namespace) -> CommandResult:
    result = commands.review_submit_command(
        Path(args.dir),
        findings_file=Path(args.file),
        subject=args.subject,
    )
    return CommandResult(result=result)


def _handle_revise(args: argparse.Namespace) -> CommandResult:
    result = commands.review_revise_command(
        Path(args.dir),
        revision_file=Path(args.file),
    )
    return CommandResult(result=result)


def _handle_recheck(args: argparse.Namespace) -> CommandResult:
    result = commands.review_recheck_command(
        Path(args.dir),
        findings_file=Path(args.file),
        subject=args.subject,
    )
    return CommandResult(result=result)


def _handle_status(args: argparse.Namespace) -> CommandResult:
    result = commands.review_status_command(Path(args.dir))
    return CommandResult(result=result)


def _handle_limitation_add(args: argparse.Namespace) -> CommandResult:
    result = commands.review_limitation_add_command(
        Path(args.dir),
        text=args.text,
        decision_id=args.decision,
        source_issue_id=args.issue,
        disclosed_in=list(args.disclosed_in or []),
    )
    return CommandResult(result=result)
