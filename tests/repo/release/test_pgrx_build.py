"""No tracked file under release/ finds a predecessor as "latest" (#1592).

`gh release view` with no tag answers GitHub's latest release, which
is the forge's opinion of newest and not what an installation can be
sitting on. The predecessor is previous_release.py's to answer. The
pgrx build's scripts themselves are tests/unit/release/test_pgrx_build.py's.
"""

import re
from pathlib import Path

from tests import support

NOT_A_PREDECESSOR = ("belt/release/repro_resolve.py",)
UNTAGGED = re.compile(r"""\brelease["',\s]*view["',]*\s+["']?--""")


def test_no_untagged_release_view() -> None:
    """Every `gh release view` in release/ names the release it reads."""
    root = support.CANON
    tracked = support.tracked(root, "release")
    found: list[str] = []
    for path in tracked:
        name = Path(path).name
        if "/testdata/" in path or name.startswith(("test_", "prop_")):
            continue
        if path in NOT_A_PREDECESSOR:
            continue
        text = (root / path).read_text(errors="replace")
        found += [
            f"{path}:{text.count(chr(10), 0, hit.start()) + 1}"
            for hit in UNTAGGED.finditer(text)
        ]
    assert found == []
