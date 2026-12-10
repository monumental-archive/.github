"""Where the package sits, and the delivered files beside it (#2177).

The files the package reads that are not Python (task bodies, tool
configs, tables) stay where the belt delivers them, named here once
from this file's place in the tree, and no other module reads its own
`__file__` to find it:

- ROOT: the tree the package sits in, the canon checkout. The belt is
  started as the tree, `-I "${ORG_CANON_DIR:?}"` (#2743), and a belt
  command that starts another starts it the same way, from ROOT;
- MISE: the belt's directory. ORG_CANON_DIR is the tree whose `mise/`
  is the belt in play, so this is that belt: no module reads it, or
  ROOT, from the environment (#2638);
- RELEASE: the release scripts.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MISE = ROOT / "mise"
RELEASE = ROOT / "release"
