#!/usr/bin/env python3
"""Canonical CLI v2 launcher for source checkouts and unpacked bundles."""

from __future__ import annotations

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
# This launcher is named mrp.py too. When an editable install already put
# src on sys.path (often later than the script directory), simply skipping
# insertion lets ``import mrp`` resolve to this file as a namespace package.
# Always move src to the front, removing duplicates of the same entry first.
_SRC = str(SRC_DIR)
sys.path[:] = [entry for entry in sys.path if entry != _SRC]
sys.path.insert(0, _SRC)

from mrp.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
