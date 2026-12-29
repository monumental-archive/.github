"""Rows for scratch.py: a run's folder in the tree, which git ignores (#3584).

Each row stands in a tree of its own and opens the folder there. What mise
makes of it is tests/repo/test_task_cache.py's.
"""

import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest

from belt import scratch, tracked

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

RULE = ".belt-*/\n"


class TaskError(Exception):
    """What a task raises in the block."""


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


def test_the_folder_is_the_belts_in_the_trees_top(tree: Path) -> None:
    """By the belt's name, and empty: it holds no `.gitignore`."""
    with scratch.folder() as run:
        assert run.parent == tree
        assert run.name.startswith(".belt-")
        assert not list(run.iterdir())


def test_the_line_is_there_before_the_folder(
    tree: Path, exclude: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no folder made, since the making is refused, the line is held."""

    def refused(**_named: object) -> None:
        raise TaskError

    monkeypatch.setattr(tempfile, "TemporaryDirectory", refused)
    with pytest.raises(TaskError), scratch.folder():
        pass
    assert exclude.read_text() == RULE
    assert [path.name for path in tree.iterdir()] == [".git"]


def test_git_sees_nothing_of_it(tree: Path, env: support.Env) -> None:
    """Neither the folder nor the file in it is the repository's."""
    with scratch.folder() as run:
        (run / "config.json").write_text("{}\n")
        assert not git(tree, env, "status", "--porcelain", "--untracked-files=all")


def test_two_runs_have_a_folder_each_and_one_line(tree: Path, exclude: Path) -> None:
    """The first to end leaves the other's files, and the line stays."""
    with scratch.folder() as run:
        (run / "config.json").write_text("one\n")
        with scratch.folder() as other:
            (other / "config.json").write_text("two\n")
        assert (run / "config.json").read_text() == "one\n"
    assert [path.name for path in tree.iterdir()] == [".git"]
    assert exclude.read_text() == RULE


def test_first_runs_at_once_write_one_line(tree: Path, exclude: Path) -> None:
    """Each takes the lock for itself, as two processes would."""
    with ThreadPoolExecutor(8) as pool:
        for done in [pool.submit(scratch.ignore) for _ in range(8)]:
            done.result()
    assert exclude.read_text() == RULE
    assert [path.name for path in tree.iterdir()] == [".git"]


@pytest.mark.parametrize(
    ("held", "after"),
    [
        pytest.param("*.log\n", f"*.log\n{RULE}", id="other rules"),
        pytest.param("*.log", f"*.log\n{RULE}", id="no newline at the end"),
        pytest.param(f"{RULE}*.log\n", f"{RULE}*.log\n", id="there"),
        pytest.param(".belt-*/", ".belt-*/", id="there, no newline"),
        pytest.param(f"# {RULE}", f"# {RULE}{RULE}", id="in a comment"),
        pytest.param(f"a\r{RULE}", f"a\r{RULE}{RULE}", id="in a line, after a CR"),
        pytest.param("\udcff\n", f"\udcff\n{RULE}", id="not UTF-8"),
    ],
)
@pytest.mark.usefixtures("tree")
def test_the_clones_own_rules_are_kept(held: str, after: str, exclude: Path) -> None:
    """The line is added below them, and only where it is missing."""
    exclude.write_bytes(held.encode(errors="surrogateescape"))
    with scratch.folder():
        pass
    assert exclude.read_bytes() == after.encode(errors="surrogateescape")


@pytest.mark.parametrize("directory", [False, True], ids=["file", "directory"])
@pytest.mark.usefixtures("tree")
def test_a_missing_exclude_file_is_made(exclude: Path, *, directory: bool) -> None:
    """Git makes both from its template, which a machine may not have."""
    exclude.unlink()
    if directory:
        exclude.parent.rmdir()
    with scratch.folder():
        assert exclude.read_text() == RULE


def test_a_linked_worktree_writes_the_main_checkouts(
    tree: Path, exclude: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git reads one exclude file for both, and the line is in it once."""
    git(tree, env, "commit", "-q", "--allow-empty", "-m", "plant")
    linked = tree.parent / "linked"
    git(tree, env, "worktree", "add", "-q", str(linked))
    with scratch.folder():
        pass
    monkeypatch.chdir(linked)
    with scratch.folder() as run:
        assert run.parent == linked
        (run / "config.json").write_text("{}\n")
        assert not git(linked, env, "status", "--porcelain")
    assert exclude.read_text() == RULE


def test_no_folder_is_left_when_the_block_raises(tree: Path, exclude: Path) -> None:
    """The error goes on, the folder is gone, and the line stays."""

    def task() -> None:
        with scratch.folder() as run:
            (run / "config.json").write_text("{}\n")
            raise TaskError

    with pytest.raises(TaskError):
        task()
    assert [path.name for path in tree.iterdir()] == [".git"]
    assert exclude.read_text() == RULE


def test_outside_a_repository_no_folder_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git cannot name the file, and that is the one error."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with (
        pytest.raises(
            tracked.GitUnanswerableError, match="git could not name its exclude file"
        ),
        scratch.folder(),
    ):
        pass
    assert not list(tmp_path.iterdir())
