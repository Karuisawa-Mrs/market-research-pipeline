"""mrp resume, mrp init and mrp validate (design sections 8.2 and 4.4).

The Step 3 engine already implements the behaviour of these three commands.
This module is the CLI adapter that the Step 4 command registration
activates.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mrp.cli.envelope import CommandResult
from mrp.engine import commands

COMMAND_NAMES: tuple[str, ...] = ("init", "resume", "validate")


def register(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    _register_init(subparsers, common_parent)
    _register_resume(subparsers, common_parent)
    _register_validate(subparsers, common_parent)


def _register_resume(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    help_text = "统一恢复视图：门状态、待答未知项、失效产物、stale 评审、下一步命令"
    parser = subparsers.add_parser(
        "resume",
        help=help_text,
        description=help_text,
        parents=[common_parent],
    )
    parser.add_argument("--dir", required=True, help="项目目录")
    parser.set_defaults(handler=_handle_resume)


def _register_init(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    help_text = "创建 v2 项目目录与状态文件"
    parser = subparsers.add_parser(
        "init",
        help=help_text,
        description=help_text,
        parents=[common_parent],
    )
    parser.add_argument("--dir", required=True, help="项目目录")
    parser.add_argument("--title", required=True, help="项目标题")
    parser.add_argument("--mode", default="full-survey", help="项目模式")
    parser.add_argument("--profile", default="academic", help="受众画像")
    parser.set_defaults(handler=_handle_init)


def _register_validate(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    common_parent: argparse.ArgumentParser,
) -> None:
    help_text = "项目只读全量校验，或 v2 技能/bundle 自检（--skill-dir）"
    parser = subparsers.add_parser(
        "validate",
        help=help_text,
        description=help_text,
        parents=[common_parent],
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--dir", "--project-dir", dest="project_dir", help="待校验的 v2 项目目录")
    target.add_argument("--skill-dir", help="待自检的技能源码树或解包后的 v2 bundle 目录")
    parser.set_defaults(handler=_handle_validate)


def _handle_resume(args: argparse.Namespace) -> CommandResult:
    result = commands.resume_project(Path(args.dir))
    return CommandResult(result=result, next_actions=list(result.get("next_actions", [])))


def _handle_init(args: argparse.Namespace) -> CommandResult:
    result = commands.init_project(
        Path(args.dir),
        title=args.title,
        mode=args.mode,
        audience_profile=args.profile,
    )
    return CommandResult(result=result, next_actions=list(result.get("next_actions", [])))


def _handle_validate(args: argparse.Namespace) -> CommandResult:
    if args.skill_dir:
        result = commands.validate_skill(Path(args.skill_dir))
        return CommandResult(result=result)
    result = commands.validate_project(Path(args.project_dir))
    return CommandResult(result=result)
