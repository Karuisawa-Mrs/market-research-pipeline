"""mrp render and mrp layout-check (Step 9, design section 8.2)."""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("render", "layout-check")

NAME = "render"


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    parser = subparsers.add_parser(
        NAME,
        help="渲染 DOCX 交付物：结构校验、原生 OMML、演练标记并登记产物",
        description="渲染 DOCX 交付物：研究设计/问卷/抽样方案/组合报告，登记产物并重建 manifest v2",
        parents=[common_parent],
    )
    parser.add_argument("--dir", required=True, help="项目目录")
    parser.add_argument(
        "--kind",
        required=True,
        choices=("research-design", "questionnaire", "sampling-fieldwork", "report"),
        help="文档类型",
    )
    parser.add_argument(
        "--input",
        required=True,
        help="输入：研究设计 Markdown 路径、已确认 questionnaire/sampling 计划 id（PL-xxx）或有效 report_source 产物 id（AR-xxx）",
    )
    parser.add_argument(
        "--profile",
        default=None,
        choices=("academic", "professional"),
        help="文档画像；省略时报告沿用 report_model 画像，其它文档沿用项目 audience_profile",
    )
    parser.add_argument(
        "--toc",
        action="store_true",
        help="仅长文档显式要求时生成目录（预填充可见条目，不生成空白 TOC 域）",
    )
    parser.set_defaults(handler=_handle_render)

    check = subparsers.add_parser(
        "layout-check",
        help="LibreOffice→PDF→PyMuPDF 逐页验收，产出绑定 DOCX 哈希的 layout_report",
        description="对已登记的有效 DOCX 交付物做逐页渲染验收；不合格退出 5，缺依赖退出 6",
        parents=[common_parent],
    )
    check.add_argument("--dir", required=True, help="项目目录")
    check.add_argument(
        "--deliverable",
        required=True,
        help="已登记 DOCX 交付物的产物 id（AR-xxx）或项目内受管相对路径",
    )
    check.set_defaults(handler=_handle_layout_check)


def _handle_render(args: argparse.Namespace) -> CommandResult:
    result = commands.render_command(
        Path(args.dir),
        kind=args.kind,
        input_value=args.input,
        profile=args.profile,
        toc=bool(args.toc),
    )
    return CommandResult(result=result)


def _handle_layout_check(args: argparse.Namespace) -> CommandResult:
    result = commands.layout_check_command(Path(args.dir), deliverable=args.deliverable)
    return CommandResult(result=result)
