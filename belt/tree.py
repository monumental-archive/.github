"""Where the package's tree is, and the delivered files in it (#2177).

The files the package reads that are not Python (task bodies, tool
configs, tables) stay where the belt delivers them, named here once:

- ROOT: the canon checkout. `ORG_CANON_DIR` when the environment states
  it and it is not empty, which the belt's `[env]` does for every task;
  otherwise the tree the package sits in, for a step that starts the
  launcher by path with no such variable. Read once, at import. Under
  mutmut the package is imported from its rewritten copy, and the tree
  it reads is still the repository's (#2199);
- MISE: the belt's own directory, `ORG_BELT_DIR` when the tree is the
  belt in play;
- RELEASE: the release scripts.
"""

import os
from pathlib import Path

ROOT = Path(os.environ.get("ORG_CANON_DIR") or Path(__file__).resolve().parent.parent)
MISE = ROOT / "mise"
RELEASE = ROOT / "release"
