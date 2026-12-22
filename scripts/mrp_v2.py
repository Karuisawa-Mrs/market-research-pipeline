#!/usr/bin/env python3
"""Compatibility source launcher for the v2 development entry (mrp2)."""

from __future__ import annotations

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
# Always put src before the scripts directory, even when an editable install
# already made the same directory importable later on sys.path. Otherwise this
# file (mrp_v2.py imports mrp) or the sibling mrp.py shadows the package.
_SRC = str(SRC_DIR)
sys.path[:] = [entry for entry in sys.path if entry != _SRC]
sys.path.insert(0, _SRC)

from mrp.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
