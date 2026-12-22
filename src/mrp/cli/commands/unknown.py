"""mrp unknown list, open, answer and waive (design section 8.2).

Key unknown item driven interview. The CLI layer only parses arguments; the
behaviour lives in mrp.engine.commands.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.domain.hashing import sha256_file
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("unknown",)

NAME = "unknown"
HELP = "关键未知项访谈：登记问题、写入回答、记录跳过"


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

    listing = actions.add_parser(
        "list", help="列出已登记的未知项", description="列出已登记的未知项"
    )
    listing.add_argument("--dir", required=True, help="项目目录")
    listing.add_argument("--gate", default=None, help="只查看指定门")
    listing.set_defaults(handler=_handle_list)

    opener = actions.add_parser(
        "open", help="登记一个 open 的关键未知项", description="登记一个 open 的关键未知项"
    )
    opener.add_argument("--dir", required=True, help="项目目录")
    opener.add_argument("--gate", required=True, help="门名称")
    opener.add_argument("--question", required=True, help="问题文本")
    opener.add_argument("--why", required=True, help="该未知项会改变哪个决定或门")
    blocking_group = opener.add_mutually_exclusive_group()
    blocking_group.add_argument(
        "--blocking",
        dest="blocking",
        action="store_true",
        help="登记为阻塞未知项（默认即为阻塞）",
    )
    blocking_group.add_argument(
        "--non-blocking",
        dest="blocking",
        action="store_false",
        help="登记为非阻塞未知项",
    )
    opener.set_defaults(blocking=True, handler=_handle_open)

    answer = actions.add_parser(
        "answer", help="写入回答摘要并关闭未知项", description="写入回答摘要并关闭未知项"
    )
    answer.add_argument("--dir", required=True, help="项目目录")
    answer.add_argument("--id", required=True, help="未知项 id")
    answer.add_argument("--answer-summary", required=True, help="非空回答摘要")
    answer.add_argument(
        "--satisfied-by",
        default=None,
        help="指向已能回答该问题的已有材料",
    )
    answer.add_argument(
        "--evidence",
        action="append",
        default=None,
        help="证据文件路径，可重复给出",
    )
    answer.set_defaults(handler=_handle_answer)

    waive = actions.add_parser(
        "waive", help="记录用户显式跳过未知项", description="记录用户显式跳过未知项"
    )
    waive.add_argument("--dir", required=True, help="项目目录")
    waive.add_argument("--id", required=True, help="未知项 id")
    waive.add_argument("--reason", required=True, help="跳过理由")
    waive.set_defaults(handler=_handle_waive)


def build_evidence_refs(paths: list[str] | None) -> list[dict[str, object]]:
    """Turn the evidence paths into evidence references with their hashes."""

    references: list[dict[str, object]] = []
    for item in paths or []:
        candidate = Path(item)
        digest = sha256_file(candidate) if candidate.is_file() else None
        references.append(
            {"kind": "external", "ref": str(item), "sha256": digest}
        )
    return references


def _handle_list(args: argparse.Namespace) -> CommandResult:
    result = commands.unknown_list_command(Path(args.dir), gate=args.gate)
    return CommandResult(result=result)


def _handle_open(args: argparse.Namespace) -> CommandResult:
    result = commands.unknown_open_command(
        Path(args.dir),
        gate=args.gate,
        question=args.question,
        why=args.why,
        blocking=bool(args.blocking),
    )
    return CommandResult(result=result)


def _handle_answer(args: argparse.Namespace) -> CommandResult:
    result = commands.unknown_answer_command(
        Path(args.dir),
        unknown_id=args.id,
        answer_summary=args.answer_summary,
        evidence_refs=build_evidence_refs(args.evidence),
        satisfied_by=args.satisfied_by,
    )
    return CommandResult(result=result)


def _handle_waive(args: argparse.Namespace) -> CommandResult:
    result = commands.unknown_waive_command(
        Path(args.dir), unknown_id=args.id, reason=args.reason
    )
    return CommandResult(result=result)
