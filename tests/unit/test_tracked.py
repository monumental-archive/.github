"""Rows for the Python producer of the tracked-file list (#1986).

`belt/tracked.py` lists exactly what git tracks (`tracked`), what it
does not (`untracked`, #2706), and whether it tracks one path (`has`,
#2013), NUL-separated and unquoted: a name with a space or a non-ASCII
letter is one entry, spelled as on disk. A git that cannot answer
raises the one error, with git's status and its own words (#2453).
Each row plants a repository in its own directory and calls the module
in process. The shell producer, and the tasks that read the list, are
tests/repo/test_tracked.py's.
"""

import io
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import tracked

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

# A git that fails every call, as git does outside a repository.
FAILING_GIT = "#!/bin/sh\necho 'git: planted failure' >&2\nexit 128\n"


def plant(
    tree: Path, files: list[str], untracked: list[str], *, env: support.Env
) -> Path:
    """Make `tree` a repository tracking `files`, with `untracked` beside them.

    Returns:
        The tree.

    """
    environ = env(tree.parent / "home")
    for name in [*files, *untracked]:
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
    subprocess.run(["git", "add", "--", *files], cwd=tree, env=environ, check=True)
    return tree


@pytest.fixture
def names(tmp_path: Path, env: support.Env) -> Path:
    """Track a spaced, an accented and a plain name, beside an untracked log.

    Returns:
        The tree.

    """
    return plant(
        tmp_path / "repo",
        ["a b.md", "é.md", "plain.md"],
        ["mutants.out/log.txt"],
        env=env,
    )


@pytest.fixture
def index(tmp_path: Path, env: support.Env) -> Path:
    """Track `kept` and `gone`, delete `gone`, leave `loose` untracked.

    Returns:
        The tree.

    """
    tree = plant(tmp_path / "repo", ["kept", "gone"], ["loose"], env=env)
    (tree / "gone").unlink()
    return tree


def fail_git(stubs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put a git that fails every call first on PATH, from `stubs`."""
    stubs.mkdir()
    (stubs / "git").write_text(FAILING_GIT)
    (stubs / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")


def test_tracked_lists_the_three_names_from_a_root(names: Path) -> None:
    """The Python producer, the same list, the untracked log absent."""
    assert sorted(tracked.tracked(root=names)) == ["a b.md", "plain.md", "é.md"]


def test_tracked_lists_the_working_directory_by_pathspec(
    names: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No root: the working directory's tree; a pathspec narrows it.

    The call inherits the environment, so it gets the fixture's: the
    suite runs under belt/git_decoy.py (#1463), which sets GIT_DIR
    and GIT_INDEX_FILE at an empty decoy repository, and an
    inheriting call would list the decoy's index. Production carries
    those two only in a git hook (pre-commit runs lint:typos,
    pre-push runs ci), where they name the repository the task runs
    in, so the list is that repository's own.
    """
    # Built before the old environment is cleared: it reads from it.
    planted = env(names.parent / "home")
    monkeypatch.chdir(names)
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in planted.items():
        monkeypatch.setenv(name, value)
    narrowed = tracked.tracked("é*")
    every = sorted(tracked.tracked())
    assert narrowed == ["é.md"]
    assert every == ["a b.md", "plain.md", "é.md"]


def test_untracked_lists_what_git_does_not_track(names: Path) -> None:
    """The log beside the three names, and nothing tracked (#2706)."""
    assert tracked.untracked(root=names) == ["mutants.out/log.txt"]


def test_untracked_under_a_dashed_directory_is_a_path(names: Path) -> None:
    """A directory starting `-` is a path to git, never an option."""
    (names / "-x").mkdir()
    (names / "-x" / "new").write_text("")
    assert tracked.untracked("-x/", root=names) == ["-x/new"]


def test_an_untracked_listing_git_cannot_make_raises_the_one_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A git that fails: its status and its words, never an empty list."""
    fail_git(tmp_path / "stubs", monkeypatch)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not list the untracked files \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.untracked(root=tmp_path)


def test_stdin_paths_reads_a_nul_separated_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name with a space or a newline is one path; empties dropped."""
    monkeypatch.setattr(sys, "stdin", io.StringIO("a b.md\0\0a\nb.md\0é.md\0"))
    assert tracked.stdin_paths() == ["a b.md", "a\nb.md", "é.md"]


def test_stdin_paths_decodes_the_descriptor_s_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A piped name that is not UTF-8 is the name os.fsdecode makes."""
    given = tmp_path / "stdin"
    given.write_bytes("é.md".encode() + b"\0\xff.md\0")
    with given.open("rb") as raw, io.TextIOWrapper(raw) as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        got = tracked.stdin_paths()
    assert got == ["é.md", "\udcff.md"]


def test_a_root_outranks_the_git_variables_inherited(
    names: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GIT_DIR and GIT_INDEX_FILE at another repository: the root's answer.

    git exports both to a hook in a linked worktree (#857), and `-C`
    does not outrank them, so a root's call drops every `GIT_*`.
    """
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere.git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "elsewhere.index"))
    listed = sorted(tracked.tracked(root=names))
    answered = (
        tracked.has("a b.md", root=names),
        tracked.has("mutants.out/log.txt", root=names),
    )
    assert (listed, answered) == (["a b.md", "plain.md", "é.md"], (True, False))


def test_split_decodes_each_entry_as_a_file_name() -> None:
    """Bytes that are not UTF-8 survive as the name os.fsdecode makes."""
    listing = b"a b.md" + b"\0" + "é.md".encode() + b"\0\xff\0"
    assert tracked.split(listing) == ["a b.md", "é.md", "\udcff"]


def test_a_failed_listing_raises_the_one_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository: git's status and its own words, in the one error."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not list the tracked files \(exit 128\):"
            r" fatal: not a git repository"
        ),
    ):
        tracked.tracked()


def test_a_failed_listing_carries_gits_words_stripped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A git that fails: the message ends at its words, the newline gone."""
    fail_git(tmp_path / "stubs", monkeypatch)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not list the tracked files \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.tracked(root=tmp_path)


def test_python_answers_from_the_index(index: Path) -> None:
    """Tracked True, untracked on disk False, tracked and deleted True."""
    got = [tracked.has(p, root=index) for p in ("kept", "loose", "gone")]
    assert got == [True, False, True]


def test_python_raises_on_a_git_that_cannot_answer(
    index: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 128 is never False."""
    fail_git(tmp_path / "stubs", monkeypatch)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether kept is tracked \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.has("kept", root=index)
