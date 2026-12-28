"""Table tests for belt/reuse_lint.py, lint:reuse's command (#2706).

reuse walks the directory it is given, so the command hands it a
scratch copy of the tracked files (belt/tracked_copy.py). A row per
branch, calling the command's `main` in this process as the launcher
ends it: no tracked REUSE.toml, or one only on disk, is the task's
skip with reuse never started; a failed copy is its status, reuse never
started; no reuse is refused, naming the file that pins it; the belt's
real reuse is red on a tracked file with no licence and green once
REUSE.toml covers it, an untracked file beside it never read.

The rows that run reuse use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import launcher, pinned, reuse_lint, tracked_copy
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


def test_a_failed_copy_is_the_command_s_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The copy's own status, and reuse never started."""
    monkeypatch.setattr(tracked_copy, "copied", lambda _scratch: 23)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    status = linted(tmp_path, {"REUSE.toml": COVERED}, monkeypatch, track)
    assert (status, capfd.readouterr()) == (23, ("", ""))


def test_no_reuse_of_the_belts_is_refused_naming_its_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The refusal names mise.pypi.toml, the file that holds the pin (#3580)."""
    monkeypatch.setattr(tracked_copy, "copied", lambda _scratch: 0)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    status = linted(tmp_path, {"REUSE.toml": COVERED}, monkeypatch, track)
    assert (status, capfd.readouterr()) == (
        1,
        ("", f"lint:reuse: reuse is not on PATH\n  {pinned.fix('pypi')}\n"),
    )


@pytest.mark.parametrize(
    ("files", "status"),
    [
        ({"REUSE.toml": "version = 1\n", "a.txt": "a\n"}, EXIT_RED),
        ({"REUSE.toml": COVERED, LICENCE: "Planted.\n", "a.txt": "a\n"}, 0),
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
