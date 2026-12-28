"""Every command that derives a version hands stele the same arguments (#3218).

Four commands start `stele derive`: the two that write a release, the
preview and the mirrors' lint. An argument that decides the version,
handed by one alone, would derive two versions from one tree. One row a
command, stele a stand-in that keeps the arguments it was started with.
"""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import release_preview, stele_derive, version_mirrors
from belt.release import prepare_release, tag_release
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

RELEASE = ".github/workflows/release.yml"
REPO = "monumental-archive/under-test"
PLAN = "plan.json"
# PATH holds git and this alone, so it uses sh and nothing else.
STELE = """#!/bin/sh
printf '%s\\0' "$@" > stele.log
"""


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(
            lambda: prepare_release.derive(REPO, Path(PLAN), ""), id="prepare-release"
        ),
        pytest.param(lambda: tag_release.derive(Path(PLAN), REPO), id="tag-release"),
        pytest.param(lambda: release_preview.main([]), id="release-preview"),
        pytest.param(lambda: version_mirrors.main([]), id="version-mirrors"),
    ],
)
def test_every_derive_call_takes_the_shared_arguments(
    command: Callable[[], object],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    store: standins.Store,
) -> None:
    """The argv each hands its runner holds `version_args()` whole."""
    tree = tmp_path / "tree"
    (tree / RELEASE).parent.mkdir(parents=True)
    (tree / RELEASE).write_text("x: 1\n")
    track(tree)
    (tree / PLAN).write_text("{}")
    monkeypatch.chdir(tree)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.setenv("MISE_INSTALLS_DIR", str(tmp_path))
    store.plant(tmp_path / "bin" / "stele", STELE)
    command()
    argv = (tree / "stele.log").read_text().split("\0")[:-1]
    shared = stele_derive.version_args()
    handed = [argv[at : at + len(shared)] for at in range(len(argv))]
    assert shared in handed, argv
