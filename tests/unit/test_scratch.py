"""Rows for scratch.py: a file kept in the tree, which git ignores (#3858).

Each row stands in a tree of its own and keeps the file there. What mise
makes of it is tests/repo/test_task_cache.py's.
"""

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import scratch, tracked

if TYPE_CHECKING:
    from tests.support import shared as support

RULE = ".belt/\n"
NAME = "config.json"
TEXT = b"{}\n"


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track) -> Path:
    """Stand in a repository whose exclude file is empty.

    Returns:
        Its top.

    """
    top = tmp_path / "tree"
    top.mkdir()
    track(top)
    (top / ".git" / "info").mkdir(exist_ok=True)
    (top / ".git" / "info" / "exclude").write_text("")
    monkeypatch.chdir(top)
    return top


@pytest.fixture
def exclude(tree: Path) -> Path:
    """Name the exclude file of the row's repository.

    Returns:
        Its path.

    """
    return tree / ".git" / "info" / "exclude"


def git(tree: Path, env: support.Env, *args: str) -> str:
    """Run git in a tree.

    Returns:
        What it printed.

    """
    return subprocess.run(
        ["git", *args], cwd=tree, env=env(), capture_output=True, text=True, check=True
    ).stdout


def held(tree: Path) -> dict[str, bytes]:
    """Read what the tree's top holds beside git's own directory.

    Returns:
        Each file's path from the top, and its bytes.

    """
    return {
        path.relative_to(tree).as_posix(): path.read_bytes()
        for top in tree.iterdir()
        if top.name != ".git"
        for path in [top, *top.rglob("*")]
        if not path.is_dir()
    }


def test_nothing_is_removed_when_the_run_ends(tree: Path) -> None:
    """A process that kept the file and ended leaves it, by its one path."""
    path = scratch.kept(NAME, TEXT)
    assert path == tree / ".belt" / NAME
    assert sorted(entry.name for entry in tree.iterdir()) == [".belt", ".git"]
    assert held(tree) == {f".belt/{NAME}": TEXT}


def test_the_line_is_there_before_the_folder(
    tree: Path, exclude: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whenever a folder is made, the line is held already."""
    lines: list[str] = []
    mkdir = Path.mkdir

    def noted(path: Path, *, exist_ok: bool) -> None:
        if path == tree / ".belt":
            lines.append(exclude.read_text())
        mkdir(path, exist_ok=exist_ok)

    monkeypatch.setattr(Path, "mkdir", noted)
    scratch.kept(NAME, TEXT)
    assert lines == [RULE]


def test_git_sees_nothing_of_it(tree: Path, env: support.Env) -> None:
    """Neither the folder nor the file in it is the repository's."""
    scratch.kept(NAME, TEXT)
    assert not git(tree, env, "status", "--porcelain", "--untracked-files=all")


def test_the_same_bytes_are_not_written_again(tree: Path, exclude: Path) -> None:
    """A tool that reads the file while another task starts sees no change."""
    path = scratch.kept(NAME, TEXT)
    os.utime(path, ns=(1, 1))
    before = path.stat()
    assert scratch.kept(NAME, TEXT) == path
    after = path.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, 1)
    assert held(tree) == {f".belt/{NAME}": TEXT}
    assert exclude.read_text() == RULE


@pytest.mark.parametrize("other", [b"", b"{}", b'{"longer": 1}\n'])
def test_other_bytes_are_written_in_place(
    other: bytes, tree: Path, exclude: Path
) -> None:
    """Whole, shorter or longer, in the file that was there."""
    path = scratch.kept(NAME, TEXT)
    inode = path.stat().st_ino
    assert scratch.kept(NAME, other) == path
    assert path.stat().st_ino == inode
    assert held(tree) == {f".belt/{NAME}": other}
    assert exclude.read_text() == RULE


def test_first_calls_at_once_leave_one_line_and_one_file(
    tree: Path, exclude: Path
) -> None:
    """Each takes the lock for itself, as two processes would."""
    with ThreadPoolExecutor(8) as pool:
        calls = [pool.submit(scratch.kept, NAME, TEXT) for _ in range(8)]
        assert {call.result() for call in calls} == {tree / ".belt" / NAME}
    assert exclude.read_text() == RULE
    assert held(tree) == {f".belt/{NAME}": TEXT}


@pytest.mark.parametrize(
    ("own", "after"),
    [
        pytest.param("*.log\n", f"*.log\n{RULE}", id="other rules"),
        pytest.param("*.log", f"*.log\n{RULE}", id="no newline at the end"),
        pytest.param(f"{RULE}*.log\n", f"{RULE}*.log\n", id="there"),
        pytest.param(".belt/", ".belt/", id="there, no newline"),
        pytest.param(f"# {RULE}", f"# {RULE}{RULE}", id="in a comment"),
        pytest.param(f"a\r{RULE}", f"a\r{RULE}{RULE}", id="in a line, after a CR"),
        pytest.param("\udcff\n", f"\udcff\n{RULE}", id="not UTF-8"),
    ],
)
@pytest.mark.usefixtures("tree")
def test_the_clones_own_rules_are_kept(own: str, after: str, exclude: Path) -> None:
    """The line is added below them, and only where it is missing."""
    exclude.write_bytes(own.encode(errors="surrogateescape"))
    scratch.kept(NAME, TEXT)
    assert exclude.read_bytes() == after.encode(errors="surrogateescape")


@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory"])
@pytest.mark.usefixtures("tree")
def test_a_missing_exclude_file_is_made(exclude: Path, *, directory: bool) -> None:
    """Git makes both from its template, which a machine may not have."""
    exclude.unlink()
    if directory:
        exclude.parent.rmdir()
    scratch.kept(NAME, TEXT)
    assert exclude.read_text() == RULE


def test_a_linked_worktree_writes_the_main_checkouts(
    tree: Path, exclude: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git reads one exclude file for both, and the line is in it once."""
    git(tree, env, "commit", "-q", "--allow-empty", "-m", "plant")
    linked = tree.parent / "linked"
    git(tree, env, "worktree", "add", "-q", str(linked))
    scratch.kept(NAME, TEXT)
    monkeypatch.chdir(linked)
    assert scratch.kept(NAME, b"[]\n") == linked / ".belt" / NAME
    assert not git(linked, env, "status", "--porcelain")
    assert held(tree) == {f".belt/{NAME}": TEXT}
    assert exclude.read_text() == RULE


def test_outside_a_repository_nothing_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git cannot name the file, and that is the one error."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError, match="git could not name its exclude file"
    ):
        scratch.kept(NAME, TEXT)
    assert not list(tmp_path.iterdir())
