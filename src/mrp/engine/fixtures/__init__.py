"""Deterministic end-to-end acceptance fixtures driven by the v2 engine."""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from mrp.domain.errors import ErrorCode, MrpError

KINDS = ("survey", "forecast")


def generate_fixture(kind: str, project_dir: Path) -> dict[str, Any]:
    """Build one finalized fixture in a staging directory and publish it atomically."""

    if kind not in KINDS:
        raise MrpError(
            ErrorCode.INVALID_ARGUMENT,
            object="--kind",
            reason="未知的夹具类型：" + str(kind),
            fix=["使用下列类型之一：" + "、".join(KINDS)],
        )
    target = Path(project_dir).resolve()
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise MrpError(
                ErrorCode.STATE_CONFLICT,
                object=str(target),
                reason="夹具输出目录已存在且非空，拒绝覆盖",
                fix=["为 --dir 指定一个新的目录"],
            )
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}-fixture-", dir=target.parent))
    try:
        if kind == "survey":
            from mrp.engine.fixtures import survey

            result = survey.generate(staging)
        else:
            from mrp.engine.fixtures import forecast

            result = forecast.generate(staging)
        if target.exists():
            target.rmdir()
        os.replace(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    result["project_dir"] = str(target)
    finalized = result.get("finalized")
    if isinstance(finalized, dict) and "project_dir" in finalized:
        finalized["project_dir"] = str(target)
    return result


def fixture_command(kind: str, project_dir: Path) -> dict[str, Any]:
    """CLI-facing alias for one fixture generation."""

    return generate_fixture(kind, project_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate deterministic v2 acceptance fixtures")
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--dir", required=True, type=Path)
    args = parser.parse_args(argv)
    result = generate_fixture(args.kind, args.dir)
    print(result["project_dir"])
    return 0


__all__ = ["KINDS", "fixture_command", "generate_fixture", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
