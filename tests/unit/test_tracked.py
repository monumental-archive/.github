"""Rows for the Python producer of the tracked-file list (#1986).

`belt/tracked.py` lists exactly what git tracks (`tracked`), whether
it tracks one path (`has`, #2013), the files to read among them
(`files` and `modes`, #3704), whether its branch has no commit
(`unborn`, #2803), whether a ref exists (`ref`, #2803) and any other
question git answers no to with a status of its own (`asked`, #3063),
NUL-separated and unquoted: a name with a space or a non-ASCII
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
from tests.support import trees

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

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


@pytest.fixture
def fail_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Callable[[], None]:
    """Let a row break git, once it has made what it asks about.

    Returns:
        A function that puts a git that fails every call first on PATH.

    """

    def fail() -> None:
        git = store.plant(tmp_path / "stubs" / "git", FAILING_GIT)
        monkeypatch.setenv("PATH", str(git.parent), prepend=os.pathsep)

    return fail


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


def test_an_answer_is_gits_standard_output(names: Path) -> None:
    """Any other command: the bytes git printed, in the root given."""
    asked = ["show", ":plain.md"]
    assert tracked.answer("read a file", asked, names) == b"x\n"


def test_an_answer_git_does_not_give_raises_the_one_error(names: Path) -> None:
    """Status 1 is no answer here: what git could not do, and its status."""
    asked = ["ls-files", "--error-unmatch", "loose"]
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list a file \(exit 1\): error: pathspec 'loose' did",
    ):
        tracked.answer("list a file", asked, names)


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
    does not outrank them, so a root's call drops every `GIT_*` that names
    a repository.
    """
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere.git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "elsewhere.index"))
    listed = sorted(tracked.tracked(root=names))
    answered = (
        tracked.has("a b.md", root=names),
        tracked.has("mutants.out/log.txt", root=names),
    )
    assert (listed, answered) == (["a b.md", "plain.md", "é.md"], (True, False))


def test_a_root_keeps_which_settings_git_reads(
    names: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GIT_CONFIG_GLOBAL turned off: the home directory's file is not opened.

    A cached lint's sandbox refuses that file, and git ends there (#3462);
    here git ends because it is no git settings at all.
    """
    home = tmp_path / "user"
    home.mkdir()
    (home / ".gitconfig").write_text("[\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    assert tracked.has("plain.md", root=names)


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
    tmp_path: Path, fail_git: Callable[[], None]
) -> None:
    """A git that fails: the message ends at its words, the newline gone."""
    fail_git()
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
    index: Path, fail_git: Callable[[], None]
) -> None:
    """Exit 128 is never False."""
    fail_git()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether kept is tracked \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.has("kept", root=index)


@pytest.fixture
def born(tmp_path: Path, env: support.Env) -> Path:
    """Make a repository whose branch `main` holds one commit.

    Returns:
        The tree.

    """
    tree = plant(tmp_path / "repo", ["kept"], [], env=env)
    environ = env(tmp_path / "home")
    for command in (["checkout", "-qB", "main"], ["commit", "-qm", "one"]):
        subprocess.run(["git", *command], cwd=tree, env=environ, check=True)
    return tree


def test_a_branch_with_no_commit_is_unborn(names: Path) -> None:
    """Files staged and nothing committed: no history yet (#2803)."""
    assert tracked.unborn(root=names)


def test_a_branch_with_a_commit_is_not_unborn(born: Path) -> None:
    """One commit is a history."""
    assert not tracked.unborn(root=born)


def test_a_detached_head_is_not_unborn(born: Path, env: support.Env) -> None:
    """HEAD on no branch names a commit itself."""
    environ = env(born.parent / "home")
    subprocess.run(
        ["git", "checkout", "-q", "--detach"], cwd=born, env=environ, check=True
    )
    assert not tracked.unborn(root=born)


def test_a_branch_git_cannot_follow_is_not_unborn(born: Path) -> None:
    """A branch's ref that holds no id is git's refusal, never "no commit yet"."""
    (born / ".git" / "refs" / "heads" / "main").write_text("x\n")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not say whether HEAD is on a branch \(exit 128\): fatal: ",
    ):
        tracked.unborn(root=born)


def test_a_ref_naming_no_object_exists_and_is_refused_when_followed(
    born: Path,
) -> None:
    """The ref is there, so not unborn; the next command says what is not."""
    (born / ".git" / "refs" / "heads" / "main").write_text(f"{'01' * 20}\n")
    assert tracked.ref("refs/heads/main", root=born)
    assert not tracked.unborn(root=born)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not walk it \(exit 128\): fatal: ",
    ):
        tracked.answer("walk it", ["rev-list", "HEAD"], born)


@pytest.mark.parametrize("held", ["", "x\n"], ids=["empty", "no id"])
def test_a_ref_git_cannot_read_is_not_absent(held: str, born: Path) -> None:
    """A ref file that holds no id: 1, where no ref at all is 2 (#2803)."""
    (born / ".git" / "refs" / "heads" / "side").write_text(held)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether refs/heads/side exists \(exit 1\):"
            r" error: failed to look up reference"
        ),
    ):
        tracked.ref("refs/heads/side", root=born)


@pytest.mark.parametrize(
    ("name", "exists"),
    [
        pytest.param("refs/heads/main", True, id="a branch"),
        pytest.param("refs/heads/other", False, id="no such branch"),
        pytest.param("refs/heads/kept", False, id="a path of that name"),
    ],
)
def test_a_ref_exists_by_its_full_name(name: str, *, exists: bool, born: Path) -> None:
    """The ref itself, never a path beside it (#2803)."""
    (born / "refs" / "heads").mkdir(parents=True)
    (born / "refs" / "heads" / "kept").write_text("")
    assert tracked.ref(name, root=born) is exists


def test_a_question_is_answered_with_what_git_printed(born: Path) -> None:
    """Status 0 is git's yes: its bytes, or none where it prints none (#3063)."""
    named = ["symbolic-ref", "-q", "HEAD"]
    silent = ["merge-base", "--is-ancestor", "HEAD", "HEAD"]
    assert tracked.asked("HEAD is on a branch", named, born) == b"refs/heads/main\n"
    assert tracked.asked("HEAD is its own ancestor", silent, born) == b""


def test_a_question_git_says_no_to_is_none(born: Path) -> None:
    """Status 1 is git's no, or the status the caller names (#3063)."""
    unset = ["config", "--get", "no.such"]
    absent = ["show-ref", "--exists", "refs/heads/x"]
    assert tracked.asked("no.such is set", unset, born) is None
    assert tracked.asked("refs/heads/x exists", absent, born, no=2) is None


@pytest.mark.parametrize(
    ("question", "no", "status"),
    [
        pytest.param(["show-ref", "--exists", "refs/heads/x"], 1, 2, id="2 for 1"),
        pytest.param(["config", "--get", "no.such"], 2, 1, id="1 for 2"),
    ],
)
def test_a_status_that_is_not_the_no_named_is_refused(
    question: list[str], no: int, status: int, born: Path
) -> None:
    """Any status but 0 and the one named: git did not say (#3063)."""
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not say whether it is there \(exit {status}\): ",
    ):
        tracked.asked("it is there", question, born, no=no)


def test_a_commit_is_named_by_any_revision_of_it(born: Path) -> None:
    """A name and the id itself: the full id, as git prints it."""
    head = tracked.answer("name HEAD", ["rev-parse", "HEAD"], born).decode().strip()
    assert tracked.commit("main", root=born) == head
    assert tracked.commit(head, root=born) == head


@pytest.mark.parametrize(
    "revision",
    [
        *("HEAD^", "0" * 40, "01" * 20, "no-such-name", "HEAD:kept", ""),
        *("^HEAD", "--all", "HEAD\n"),
    ],
    ids=[
        *("a root's parent", "zeros", "absent", "no such name", "a blob", "empty"),
        *("negated", "an option", "a line break"),
    ],
)
def test_a_revision_that_is_no_commit_is_none(revision: str, born: Path) -> None:
    """Every way of there being none, and no refusal (#2803)."""
    assert tracked.commit(revision, root=born) is None


def test_a_commit_git_cannot_ask_after_is_not_absent(
    fail_git: Callable[[], None],
) -> None:
    """A git that fails: its status and its words, never "no such commit"."""
    fail_git()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether 'HEAD' is a commit \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.commit("HEAD")


def test_a_ref_git_cannot_ask_after_is_not_absent(
    fail_git: Callable[[], None],
) -> None:
    """A git that fails: its status and its words, never "no such ref"."""
    fail_git()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether refs/heads/x exists \(exit 128\):"
            r" git: planted failure$"
        ),
    ):
        tracked.ref("refs/heads/x")


def test_no_repository_is_not_an_unborn_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The working directory is no repository: git's status and its words."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether HEAD is on a branch \(exit 128\):"
            r" fatal: not a git repository"
        ),
    ):
        tracked.unborn()


def test_the_files_to_read_are_files() -> None:
    """None gone, linked, a submodule's or untracked, and each with its mode."""
    with trees.standing(
        {"a.md": "", "d/é b.md": "", "gone.md": None, "x.txt": ""},
        untracked={"loose.md": ""},
        submodules=["sub.md"],
    ) as root:
        (root / "link.md").symlink_to("a.md")
        trees.git(root, "add", "--", "link.md")
        trees.git(root, "update-index", "--chmod=+x", "--", "a.md")
        every = ["a.md", "d/é b.md", "gone.md", "link.md", "sub.md"]
        assert tracked.tracked("*.md") == every
        assert tracked.files("*.md") == ["a.md", "d/é b.md"]
        assert tracked.modes("*.md") == {"a.md": "100755", "d/é b.md": "100644"}
        assert tracked.files() == ["a.md", "d/é b.md", "x.txt"]


def test_the_files_of_a_root_are_that_trees(
    names: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listed and looked for under the root, not the working directory."""
    monkeypatch.chdir(tmp_path)
    assert tracked.files(":!plain.md", root=names) == ["a b.md", "é.md"]


@pytest.mark.parametrize("path", ["*", ":/", "docs/*.md", ":!belt", "docs", "docs/"])
def test_a_pattern_or_a_directory_is_no_tracked_file(path: str) -> None:
    """Each matches something in the tree, and names no file of it (#3704)."""
    with trees.standing({"docs/a.md": "", "b.md": ""}):
        assert tracked.tracked(path)
        assert not tracked.has(path)


def test_a_name_spelled_as_a_pattern_is_that_file() -> None:
    """A tracked `[a].md` is itself, and not `a.md`; `-x` is no option."""
    with trees.standing({"[a].md": "", "b.md": None, "-x": ""}, submodules=["sub"]):
        assert tracked.has("[a].md")
        assert tracked.has("-x")
        assert tracked.has("b.md")
        assert tracked.has("sub")
        assert not tracked.has("a.md")
