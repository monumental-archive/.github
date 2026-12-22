"""Table tests for belt/tracked_copy.py, the scratch copy trivy and reuse scan.

A row per branch, calling `copied` in this process on a tree it tracks:
the copy holds exactly the tracked files, an untracked one left out and
a tracked link kept a link (#86); a tracked file gone from the disk is
rsync's own red, its status returned (rsync's 23, a partial transfer);
no rsync is one line naming the task, and 127 (belt/tool_run.py `run`).
"""

from typing import TYPE_CHECKING

from belt import launcher, tracked_copy
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest


# rsync's status for a transfer that could not copy every file.
PARTIAL = 23


def listing(root: Path) -> list[str]:
    """List every path under a tree, from its top.

    Returns:
        The paths, sorted.

    """
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_the_copy_holds_the_tracked_files_a_link_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """Tracked files and the tracked link; the untracked file left out."""
    tree, scratch = tmp_path / "tree", tmp_path / "scratch"
    (tree / "sub").mkdir(parents=True)
    scratch.mkdir()
    (tree / "sub" / "a.txt").write_text("a\n")
    (tree / "link.txt").symlink_to("sub/a.txt")
    track(tree)
    (tree / "untracked.txt").write_text("u\n")
    monkeypatch.chdir(tree)
    assert tracked_copy.copied(scratch) == 0
    assert listing(scratch) == ["link.txt", "sub", "sub/a.txt"]
    assert str((scratch / "link.txt").readlink()) == "sub/a.txt"
    assert (scratch / "sub" / "a.txt").read_text() == "a\n"


def test_a_tracked_file_gone_is_rsync_s_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """The red is rsync's: its words name the file, its status is returned."""
    tree, scratch = tmp_path / "tree", tmp_path / "scratch"
    tree.mkdir()
    scratch.mkdir()
    (tree / "gone.txt").write_text("g\n")
    track(tree)
    (tree / "gone.txt").unlink()
    monkeypatch.chdir(tree)
    assert tracked_copy.copied(scratch) == PARTIAL
    assert "gone.txt" in capfd.readouterr().err


def test_no_rsync_is_one_line_and_127(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """A machine with no rsync: the task's one line, 127, no traceback."""
    tree, scratch = tmp_path / "tree", tmp_path / "scratch"
    tree.mkdir()
    scratch.mkdir()
    (tree / "a.txt").write_text("a\n")
    track(tree)
    as_task("lint:trivy")
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.chdir(tree)
    assert launcher.ended(lambda: tracked_copy.copied(scratch)) == 127
    assert capfd.readouterr() == (
        "",
        "lint:trivy: rsync: No such file or directory\n",
    )
