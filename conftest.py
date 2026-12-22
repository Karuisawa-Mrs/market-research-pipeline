"""Pytest bootstrap for the whole repository.

Two runtimes live in this tree: the v1 runtime in "scripts/mrp_core" and the
v2 runtime in "src/mrp". The package name "mrp" must always resolve to the v2
package under "src/mrp".

The v1 launcher "scripts/mrp.py" is a plain module also named "mrp", and
"scripts/build_skill_bundle.py" inserts "scripts" at sys.path[0] when it is
imported. That makes "import mrp" resolve to the launcher instead of the v2
package, which breaks every v2 test. This bootstrap puts the v2 source root
first and drops an already imported non-package "mrp", so test collection
order can never change which package the tests get.

Keeping this in one place also lets each refactor commit stay independently
revertible: no test module depends on a bootstrap that belongs to another
commit.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
SCRIPTS = ROOT / "scripts"

for _path in (SRC, SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# Keep the v2 source root ahead of the scripts directory, where the v1
# launcher would shadow the "mrp" package.
sys.path.remove(str(SRC))
sys.path.insert(0, str(SRC))

_stale_mrp = sys.modules.get("mrp")
if _stale_mrp is not None and not hasattr(_stale_mrp, "__path__"):
    del sys.modules["mrp"]
