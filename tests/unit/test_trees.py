"""Rows for the planted git tree a property stands in (#3683).

Each state is held against git's own two answers on the tree: what it lists
(`git ls-files`) and what it says has changed (`git status`).
"""

import subprocess
import sys
from pathlib import Path

import pytest

from belt import tracked
from tests.support import shared as support
from tests.support import trees


def git(*command: str) -> list[str]:
    """Ask git, in the tree the row stands in.

    Returns:
        Its NUL-separated answer.

    """
    done = subprocess.run(
        ["git", *command], env=support.environment(), capture_output=True, check=True
    )
    return tracked.split(done.stdout)


def listed() -> list[str]:
    """List what git tracks.

    Returns:
        The paths, in git's order.

    """
    return git("ls-files", "-z")


def changed() -> list[str]:
    """Ask what git says of each path.

    Returns:
        The two letters of its state and the path, for each.

    """
    return git("status", "--porcelain", "--untracked-files=all", "-z")


def test_a_file_is_tracked_with_its_bytes() -> None:
    """Text is written as UTF-8 and bytes as they are, line ends and all."""
    with trees.standing({"a.md": "é\r\n", "b/c.md": b"\xff\r"}) as root:
        assert (listed(), changed()) == (["a.md", "b/c.md"], ["A  a.md", "A  b/c.md"])
        assert (root / "a.md").read_bytes() == b"\xc3\xa9\r\n"
        assert (root / "b" / "c.md").read_bytes() == b"\xff\r"


def test_a_file_with_no_content_is_tracked_and_deleted() -> None:
    """Git lists it, and it is not on disk."""
    with trees.standing({"a.md": "", "b/gone.md": None}) as root:
        assert listed() == ["a.md", "b/gone.md"]
        assert changed() == ["A  a.md", "AD b/gone.md"]
        assert not (root / "b" / "gone.md").exists()


def test_an_untracked_file_is_on_disk_alone() -> None:
    """Beside a tracked one or with none."""
    with trees.standing({"a.md": ""}, untracked={"b/note.md": b"\xff"}) as root:
        assert (listed(), changed()) == (["a.md"], ["A  a.md", "?? b/note.md"])
        assert (root / "b" / "note.md").read_bytes() == b"\xff"
    with trees.standing({}, untracked={"note.md": "x"}):
        assert (listed(), changed()) == ([], ["?? note.md"])


def test_a_submodule_is_an_entry_of_the_index_and_a_directory() -> None:
    """Listed as a path like a file's, and its entry is a commit's."""
    with trees.standing({"a.md": ""}, submodules=["b/lib", "with, comma"]) as root:
        assert listed() == ["a.md", "b/lib", "with, comma"]
        assert changed() == ["A  a.md", "A  b/lib", "A  with, comma"]
        assert (root / "b" / "lib").is_dir()
        stages = git("ls-files", "--stage", "-z")
        assert [stage.split()[0] for stage in stages] == ["100644", "160000", "160000"]


def test_a_tracked_name_is_its_own_and_no_pattern() -> None:
    """A name git reads as a pathspec or an option, and one it would ignore."""
    names = ["*.md", "-n", ":(top)x", "a\nb", "ignored"]
    files = {**dict.fromkeys(names, ""), ".gitignore": "ignored\n"}
    with trees.standing(files, untracked={"other.md": ""}):
        assert listed() == sorted(files)


@pytest.mark.skipif(
    sys.platform == "darwin", reason="macOS refuses a file name that is not UTF-8"
)
def test_a_name_that_is_not_utf8_is_the_one_git_gives() -> None:
    """A byte that is no text, in a file's name and in a submodule's."""
    file, submodule = "a\udcff.md", "b\udcfe"
    with trees.standing({file: ""}, submodules=[submodule]):
        assert tracked.tracked() == [file, submodule]
        assert tracked.has(file)


def test_a_tree_with_nothing_in_it_is_a_repository() -> None:
    """Git answers there, and with no file."""
    with trees.standing({}):
        assert (listed(), changed(), tracked.unborn()) == ([], [], True)


def test_nothing_done_in_a_tree_is_in_the_next() -> None:
    """Not a commit, a ref, a setting nor a file; one inside another stands too."""
    with trees.standing({"a.md": ""}) as first:
        git("commit", "-q", "--no-gpg-sign", "-m", "planted")
        git("tag", "--no-sign", "v1.0.0")
        git("config", "user.name", "someone")
        with trees.standing({"b.md": ""}) as second:
            assert (listed(), tracked.unborn()) == (["b.md"], True)
            assert git("tag") == []
            assert "someone" not in (second / ".git" / "config").read_text()
        assert (listed(), Path.cwd()) == (["a.md"], first)


def test_the_block_leaves_the_directory_and_removes_the_tree() -> None:
    """Also when its body raises, and the error is the body's."""
    before = Path.cwd()

    def failing() -> None:
        with trees.standing({"a.md": ""}) as root:
            assert Path.cwd() == root
            raise RuntimeError(str(root))

    with pytest.raises(RuntimeError) as raised:
        failing()
    assert Path.cwd() == before
    assert not Path(str(raised.value)).exists()
