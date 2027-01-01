"""Table tests for belt/reuse_lint.py, lint:reuse's command (#2706).

reuse walks the directory it is given, so the command hands it a
scratch copy of the tracked files (belt/tracked_copy.py). A row per
branch, calling the command's `main` in this process as the launcher
ends it: no tracked REUSE.toml, or one only on disk, is the task's
skip with reuse never started; a tracked file that cannot be copied is
refused, naming it, reuse never started; a tree that does not track the
file that pins reuse is refused, naming it; the belt's real reuse is red
on a tracked file with no licence and green once REUSE.toml covers it, an
untracked file beside it never read.

The rows that run reuse use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import launcher, reuse_lint
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

COVERED = """\
version = 1

[[annotations]]
path = "**"
SPDX-FileCopyrightText = "2026 Planted"
SPDX-License-Identifier = "0BSD"
"""
# The licence text REUSE.toml's identifier needs beside it.
LICENCE = "LICENSES/0BSD.txt"
# The environment file reuse is pinned in.
PYPI = "mise.pypi.toml"
EXIT_RED = 1


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task("lint:reuse")


pytestmark = pytest.mark.usefixtures("_task")


def linted(
    tree: Path,
    files: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    untracked: tuple[str, ...] = (),
) -> int:
    """Track the files, plant the untracked ones, and run the command.

    Returns:
        The command's status, as the launcher ends it.

    """
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    track(tree)
    for rel in untracked:
        (tree / rel).write_text("no licence\n")
    monkeypatch.chdir(tree)
    return launcher.ended(lambda: reuse_lint.main([]))


@pytest.mark.parametrize(
    "untracked", [(), ("REUSE.toml",)], ids=["absent", "untracked"]
)
def test_no_reuse_toml_tracked_is_the_task_s_skip(
    untracked: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The task's own line, 0, reuse unstarted."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    status = linted(tmp_path, {"a.txt": "a\n"}, monkeypatch, track, untracked)
    assert (status, capfd.readouterr()) == (
        0,
        ("lint:reuse: no tracked REUSE.toml, skipped\n", ""),
    )


def test_a_file_that_cannot_be_copied_is_refused_naming_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """A tracked file gone from disk: the copy's one finding, reuse never started."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    (tmp_path / "REUSE.toml").write_text(COVERED)
    (tmp_path / "gone.txt").write_text("g\n")
    track(tmp_path)
    (tmp_path / "gone.txt").unlink()
    monkeypatch.chdir(tmp_path)
    assert (launcher.ended(lambda: reuse_lint.main([])), capfd.readouterr()) == (
        1,
        (
            "",
            "lint:reuse: gone.txt: could not be copied: No such file or directory\n",
        ),
    )


def test_a_tree_without_the_pypi_file_is_refused_naming_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Whatever PATH holds, and reuse never started (#3589)."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    files = {"REUSE.toml": COVERED}
    status = linted(tmp_path, files, monkeypatch, track)
    assert (status, capfd.readouterr()) == (
        1,
        (
            "",
            (
                "lint:reuse: reuse is of the pypi environment, which this tree"
                " lacks\n"
                f"  {support.lacks('pypi')}\n"
            ),
        ),
    )


@pytest.mark.parametrize(
    ("files", "status"),
    [
        ({"REUSE.toml": "version = 1\n", PYPI: "", "a.txt": "a\n"}, EXIT_RED),
        ({"REUSE.toml": COVERED, LICENCE: "Planted.\n", PYPI: "", "a.txt": "a\n"}, 0),
    ],
    ids=["unlicensed", "covered"],
)
def test_reuse_s_status_is_the_command_s(
    files: dict[str, str],
    status: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> None:
    """A file with no licence is reuse's red; covered, its 0, untracked unread."""
    support.tool("reuse")
    assert linted(tmp_path, files, monkeypatch, track, ("b.txt",)) == status


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        reuse_lint.main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.startswith("usage: belt reuse-lint")
