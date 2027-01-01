"""Table tests for belt/tracked_copy.py, the scratch copy trivy and reuse scan.

Each row calls `copied` in this process on a tree it tracks. The copy
holds exactly the tracked files, each as it is on disk with its mode, and
no untracked one (#86); a PATH with git alone is enough to make it
(#4007). A tracked link is kept a link, whatever it names. A tracked file
gone from the disk is left out (#4011), and one that is there and cannot
be copied is refused by name.
"""

import os
from typing import TYPE_CHECKING

import pytest

from belt import findings, tracked_copy
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make the tree a row fills and tracks, and stand in it.

    Returns:
        The tree, empty.

    """
    made = tmp_path / "tree"
    made.mkdir()
    monkeypatch.chdir(made)
    return made


@pytest.fixture
def scratch(tmp_path: Path) -> Path:
    """Make the directory a row copies into.

    Returns:
        The directory, empty.

    """
    made = tmp_path / "scratch"
    made.mkdir()
    return made


def test_git_alone_on_path_copies_the_tracked_files(
    tree: Path,
    scratch: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> None:
    """Each tracked file as it is on disk, mode and all; the untracked one left out."""
    (tree / "sub" / "deep").mkdir(parents=True)
    (tree / "sub" / "deep" / "a.txt").write_text("a\n")
    (tree / "sub" / "deep" / "run").write_text("r\n")
    (tree / "sub" / "deep" / "run").chmod(0o755)
    track(tree)
    (tree / "untracked.txt").write_text("u\n")
    (tree / "sub" / "deep" / "a.txt").write_text("edited\n")
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    tracked_copy.copied(scratch)
    files = [path for path in scratch.rglob("*") if path.is_file()]
    assert {
        str(path.relative_to(scratch)): (path.read_text(), os.access(path, os.X_OK))
        for path in files
    } == {"sub/deep/a.txt": ("edited\n", False), "sub/deep/run": ("r\n", True)}


@pytest.mark.parametrize(
    "target", ["sub/a.txt", "sub", "gone"], ids=["file", "directory", "dangling"]
)
def test_a_tracked_link_is_copied_as_a_link(
    target: str, tree: Path, scratch: Path, track: support.Track
) -> None:
    """The link itself, never what it names, which need not be there."""
    (tree / "sub").mkdir()
    (tree / "sub" / "a.txt").write_text("a\n")
    (tree / "link").symlink_to(target)
    track(tree)
    tracked_copy.copied(scratch)
    assert str((scratch / "link").readlink()) == target


def test_a_tracked_file_gone_from_disk_is_left_out(
    tree: Path, scratch: Path, track: support.Track
) -> None:
    """Alone, or with its directory, whose name a file may have taken."""
    for name in ("a/gone", "b/gone", "c/gone", "kept"):
        (tree / name).parent.mkdir(exist_ok=True)
        (tree / name).write_text("x\n")
    track(tree)
    for name in ("a", "b", "c"):
        (tree / name / "gone").unlink()
    (tree / "b").rmdir()
    (tree / "c").rmdir()
    (tree / "c").write_text("a file\n")
    tracked_copy.copied(scratch)
    assert [path.name for path in scratch.rglob("*")] == ["kept"]


@pytest.mark.parametrize("sealed", ["sub/a.txt", "sub"], ids=["file", "directory"])
def test_a_file_that_cannot_be_read_is_refused_by_name(
    sealed: str, tree: Path, scratch: Path, track: support.Track
) -> None:
    """The file is the subject, the system's reason said: it is not gone."""
    (tree / "sub").mkdir()
    (tree / "sub" / "a.txt").write_text("a\n")
    track(tree)
    mode = (tree / sealed).stat().st_mode
    (tree / sealed).chmod(0)
    try:
        with pytest.raises(findings.RefusedError) as refused:
            tracked_copy.copied(scratch)
    finally:
        (tree / sealed).chmod(mode)
    assert refused.value.subject == "sub/a.txt"
    assert str(refused.value) == "could not be copied: Permission denied"
