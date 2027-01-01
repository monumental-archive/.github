"""fix:citation on the canon's own files (#316, #327, #1589).

Read from the canon's tracked tree: its stamped CITATION.cff renders
unchanged from its own REUSE.toml and .badge-states, where its own
self-publish.yml mints a DOI (#3886). The command's own
rows are tests/unit/test_citation.py's, whose planted repository this
row uses.
"""

from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support.citation import Repo, run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support


@pytest.fixture
def repo(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Repo:
    """Give the row its own repository, run as fix:citation.

    Returns:
        The row's Repo.

    """
    as_task("fix:citation")
    return Repo(tmp_path, env, monkeypatch)


def test_the_canons_stamped_citation_renders_unchanged(
    capfd: pytest.CaptureFixture[str], repo: Repo
) -> None:
    """The canon's own files: the release wrote date-released bare.

    The stamper rewrites the line unquoted at every release, so a
    render that quoted it reddened lint:citation on every release
    pull request (measured on canon v1.20.0's). The canon's REUSE.toml
    names two expressions (#1589), so its licence is the `licence`
    line beside it.
    """
    names = (
        "REUSE.toml",
        ".badge-states",
        "CITATION.cff",
        ".github/workflows/self-publish.yml",
    )
    files = {name: (repo_support.CANON / name).read_text() for name in names}
    repo.plant(files)
    status, out, err = run(capfd)
    assert (status, err) == (0, []), err
    assert out == [
        "fix:citation: rendered CITATION.cff (licence 0BSD, author Carl Allen)"
    ]
    assert (repo.root / "CITATION.cff").read_text() == files["CITATION.cff"]
