"""Allow python -m mrp."""

from __future__ import annotations

from mrp.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
