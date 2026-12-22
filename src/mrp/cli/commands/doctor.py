"""mrp doctor command (design sections 8.2 and 9.5)."""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine.doctor import run_doctor

COMMAND_NAMES: tuple[str, ...] = ("doctor",)

NAME = "doctor"
HELP = "检查 Python、依赖、Pandoc、LibreOffice、PyMuPDF、写权限与内嵌资源"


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
    parser.add_argument(
        "--dir",
        default=None,
        help="检查该目标目录是否可写（目录可不存在，将检查最近的已存在上级）",
    )
    parser.set_defaults(handler=handle)


def handle(args: argparse.Namespace) -> CommandResult:
    from mrp.cli.commands import command_names

    project_dir = Path(args.dir).expanduser() if args.dir else None
    report = run_doctor(project_dir, commands=command_names())
    return CommandResult(result=report, warnings=list(report.get("warnings", [])))
