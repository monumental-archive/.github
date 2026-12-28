"""Tests for belt/arbitre.py, how the belt starts arbitre (#3538).

The environment shellcheck is started in, with and without options of the
machine's own, and the files every command reads, or their skip. What
arbitre makes of them is each command's own file.
"""

from typing import TYPE_CHECKING

import pytest

from belt import arbitre
from belt.skipped import Skip
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        pytest.param(None, [], id="unset"),
        pytest.param("-x --severity=style", ["-x", "--severity=style"], id="set"),
    ],
)
def test_shellcheck_is_pointed_at_the_canon_tree(
    given: str | None, kept: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The machine's own options, then the tree; the rest as it was."""
    monkeypatch.setenv("BESIDE", "kept")
    monkeypatch.delenv("SHELLCHECK_OPTS", raising=False)
    if given is not None:
        monkeypatch.setenv("SHELLCHECK_OPTS", given)
    environment = arbitre.environment()
    assert environment["SHELLCHECK_OPTS"].split() == [*kept, f"--source-path={ROOT}"]
    assert environment["BESIDE"] == "kept"


def test_the_tracked_files_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): workflows and actions, then templates."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert arbitre.files() == Skip("no workflows, actions or templates")
    names = [".github/workflows/w.yml", "x/action.yml", "workflow-templates/t.yml"]
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    track(tmp_path)
    assert arbitre.files() == names
