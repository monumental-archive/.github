"""Rows for scratch.py: a run's folder in the tree, which git ignores (#3584).

Each row stands in a tree of its own and opens the folder there. What mise
makes of it is tests/repo/test_task_cache.py's.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import scratch

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


class TaskError(Exception):
    """What a task raises in the block."""


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track) -> Path:
    """Stand in an empty repository.

    Returns:
        Its top.

    """
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_the_folder_is_the_belts_in_the_trees_top(tree: Path) -> None:
    """One entry there, by the belt's name, and the caller's folder is empty."""
    with scratch.folder() as run:
        (made,) = set(tree.iterdir()) - {tree / ".git"}
        assert made.name.startswith(".belt-")
        assert run.parent == made
        assert not list(run.iterdir())


def test_git_ignores_it_before_the_caller_writes_and_after(
    tree: Path, env: support.Env
) -> None:
    """Its `.gitignore` is there first, and git sees neither it nor the file."""
    with scratch.folder() as run:
        assert (run.parent / ".gitignore").read_text() == "*\n"
        (run / "config.json").write_text("{}\n")
        said = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=tree,
            env=env(),
            capture_output=True,
            text=True,
            check=True,
        )
        assert not said.stdout


def test_two_runs_have_a_folder_each(tree: Path) -> None:
    """The first to end leaves the other's files."""
    with scratch.folder() as run:
        (run / "config.json").write_text("one\n")
        with scratch.folder() as other:
            (other / "config.json").write_text("two\n")
        assert (run / "config.json").read_text() == "one\n"
    assert [path.name for path in tree.iterdir()] == [".git"]


def test_nothing_is_left_when_the_block_raises(tree: Path) -> None:
    """The error goes on, and the folder is gone with what it held."""

    def task() -> None:
        with scratch.folder() as run:
            (run / "config.json").write_text("{}\n")
            raise TaskError

    with pytest.raises(TaskError):
        task()
    assert [path.name for path in tree.iterdir()] == [".git"]
