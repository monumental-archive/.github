"""No tracked release script or helper finds a predecessor as "latest" (#1592).

`gh release view` with no tag answers GitHub's latest release, which
is the forge's opinion of newest and not what an installation can be
sitting on. The predecessor is previous_release.py's to answer. The
law reads the release scripts under release/ and the release helpers
under belt/release/, where #2191 moved them. The pgrx build's scripts
themselves are tests/unit/release/test_pgrx_build.py's.
"""

import re
from pathlib import Path
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

RELEASE = ("release", "belt/release")
NOT_A_PREDECESSOR = ("belt/release/repro_resolve.py",)
UNTAGGED = re.compile(r"""\brelease["',\s]*view["',]*\s+["']?--""")


def untagged(root: Path) -> list[str]:
    """Find each `gh release view` that names no release.

    Returns:
        `path:line` for each, in git's order, the one file that does
        not look for a predecessor aside.

    """
    found: list[str] = []
    for path in repo_support.tracked(root, *RELEASE):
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
    return found


def test_no_untagged_release_view() -> None:
    """Every `gh release view` the canon's release code runs names its release."""
    assert untagged(repo_support.CANON) == []


def test_an_untagged_view_in_a_release_helper_is_named(
    tmp_path: Path, track: support.Track
) -> None:
    """Planted: a helper under belt/release/ reads the latest release."""
    helper = tmp_path / "belt" / "release" / "fetch.py"
    helper.parent.mkdir(parents=True)
    helper.write_text(
        "import subprocess\n"
        'subprocess.run(["gh", "release", "view", "--json", "tagName"])\n'
    )
    script = tmp_path / "release" / "fetch.sh"
    script.parent.mkdir()
    script.write_text('gh release view "v${VERSION}" --json assets\n')
    excluded = tmp_path / NOT_A_PREDECESSOR[0]
    excluded.write_text("gh release view --json tagName\n")
    track(tmp_path)
    assert untagged(tmp_path) == ["belt/release/fetch.py:2"]
