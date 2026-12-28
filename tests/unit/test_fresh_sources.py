"""Table tests for `belt fresh-sources`: belt/fresh_sources.py, in process (#3389).

Each row plants a git tree whose files are all as old as OLD, stands in
it and calls the command's `main`. What cargo makes of the times is
tests/repo/test_fresh_sources.py's.
"""

import os
import time
from typing import TYPE_CHECKING

import pytest

from belt import fresh_sources, tracked

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

# A time long before any run of the suite.
OLD = 1_000_000_000


@pytest.fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant a repository of two old files and stand in it.

    Returns:
        The tree.

    """
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    for name in ("Cargo.toml", "src/a b.rs"):
        (root / name).write_text("")
        os.utime(root / name, (OLD, OLD))
    track(root)
    monkeypatch.chdir(root)
    return root


def test_every_tracked_file_gets_the_present_time(
    tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each one's time is the command's, and the line counts them."""
    before = time.time()
    assert fresh_sources.main([]) == 0
    after = time.time()
    for name in ("Cargo.toml", "src/a b.rs"):
        # A file system may keep a time coarser than the clock's.
        assert before - 1 <= (tree / name).stat().st_mtime <= after + 1
    assert capfd.readouterr() == (
        "fresh-sources: 2 tracked files given the present time\n",
        "",
    )


def test_an_untracked_file_is_left(tree: Path) -> None:
    """What the job restored or made keeps its own time."""
    built = tree / "built"
    built.write_text("")
    os.utime(built, (OLD, OLD))
    assert fresh_sources.main([]) == 0
    assert built.stat().st_mtime == OLD


def test_a_tracked_name_with_no_file_is_passed_over(
    tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """A link to nothing and a deleted file: neither made, the rest done."""
    (tree / "link").symlink_to("nowhere")
    track(tree)
    (tree / "Cargo.toml").unlink()
    assert fresh_sources.main([]) == 0
    assert (tree / "src" / "a b.rs").stat().st_mtime > OLD
    assert not (tree / "nowhere").exists()
    assert not (tree / "Cargo.toml").exists()
    assert capfd.readouterr().out == (
        "fresh-sources: 1 tracked files given the present time\n"
    )


def test_a_git_that_cannot_answer_ends_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository: git's refusal, and no line that says it was done."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the tracked files \(exit 128\):",
    ):
        fresh_sources.main([])
