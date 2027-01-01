"""lint:citation on the canon's own sources (#1911, #2706).

The sources are this repository's own REUSE.toml, .badge-states,
CITATION.cff and self-publish.yml, the workflow that mints its DOI
(#3886), read from its tracked tree, so the row is the canon's real
render: it plants them in a tracked tree, stands in it, and calls
the command's `main` in this process. The command's own rows are
tests/unit/test_citation_check.py's.
"""

from typing import TYPE_CHECKING

from belt import citation_check
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from tests.support import shared as support


def test_the_canons_own_citation_agrees(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon's own citation against its own sources: ok."""
    as_task("lint:citation")
    workflow = ".github/workflows/self-publish.yml"
    (tmp_path / workflow).parent.mkdir(parents=True)
    for name in ("REUSE.toml", ".badge-states", "CITATION.cff", workflow):
        (tmp_path / name).write_bytes((repo_support.CANON / name).read_bytes())
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert (citation_check.main([]), *capfd.readouterr()) == (
        0,
        "lint:citation: CITATION.cff agrees with REUSE.toml\n",
        "",
    )
