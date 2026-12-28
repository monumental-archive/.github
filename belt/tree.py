"""Where the package sits, and the delivered files beside it (#2177).

The files the package reads that are not Python (task bodies, tool
configs, tables) stay where the belt delivers them, named here once
from this file's place in the tree, and no other module reads its own
`__file__` to find it:

- ROOT: the tree the package sits in: the canon commit mise fetched the
  belt's tasks from (#3459), or the canon's checkout. The belt is
  started as the tree, `python -I <tree>` (#2743), and a belt command
  that starts another starts it the same way, from ROOT;
- MISE: the belt's directory in it. No module reads either from the
  environment (#2638);
- RELEASE: the release scripts.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MISE = ROOT / "mise"
RELEASE = ROOT / "release"
