"""Table tests for `lint:dco`: belt/dco.py, called in process (#2191).

Each row plants a git tree whose `origin/main` is its first commit,
stands in it, and calls the command's `main`; each branch's message is
asserted whole.

The task once asked with `git log | grep "^Signed-off-by:" | grep -qF
"<email>"`: the last reader stopped at its first match, the trailer
grep was then killed writing the rest, and pipefail called a
signed-off commit unsigned (#1637). The first row keeps that case.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import dco, launcher, tracked
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "lint:dco"
SIGN_OFF = f"Signed-off-by: {support.IDENTITY_NAME} <{support.IDENTITY_EMAIL}>"
MISSING = "lint:dco: commits missing a sign-off matching their author:"
FIX = "  fix with: git commit -s   (or: git rebase --signoff origin/main)\n"


class Tree:
    """A planted repository, stood in by the row."""

    def __init__(self, root: Path, *, env: support.Env) -> None:
        """Hold the tree's directory, and its environment, homed beside it."""
        self.dir = root
        self.env = env(root.parent / "home")

    def git(self, *args: str, stdin: str | None = None) -> str:
        """Run git in the tree.

        Returns:
            git's standard output.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.dir,
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit(self, message: str, *extra: str) -> str:
        """Commit nothing with this message.

        Returns:
            The commit's sha.

        """
        self.git("commit", "-q", "--allow-empty", *extra, "-F", "-", stdin=message)
        return self.git("rev-parse", "HEAD").strip()


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Plant a tree with a base commit as origin/main, and stand in it.

    Returns:
        The tree.

    """
    root = Path(str(tmp_path)) / "repo"
    root.mkdir()
    planted = Tree(root, env=env)
    for name, value in planted.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(root)
    as_task(TASK)
    planted.git("init", "-q", "-b", "feature")
    planted.git("commit", "-q", "--allow-empty", "-m", "base")
    planted.git("update-ref", "refs/remotes/origin/main", "HEAD")
    return planted


def judged(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the command in the tree, ended as the launcher ends it.

    Returns:
        Its status, standard output and standard error.

    """
    status = launcher.ended(lambda: dco.main([*argv]))
    out, err = capfd.readouterr()
    return status, out, err


def test_a_sign_off_ahead_of_many_trailers_is_found(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The author's sign-off, then 4,000 more: the commit is signed."""
    others = "".join(
        f"Signed-off-by: Co {n} <co{n}@example.invalid>\n" for n in range(4000)
    )
    tree.commit(f"fix: planted\n\n{SIGN_OFF}\n{others}")
    assert judged(capfd) == (0, "lint:dco: 1 commits signed off\n", "")


def test_a_lowercase_trailer_counts(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The trailer's key is matched in any case."""
    tree.commit(f"fix: planted\n\n{SIGN_OFF.lower()}\n")
    tree.commit(f"fix: planted\n\n{SIGN_OFF}\n")
    assert judged(capfd) == (0, "lint:dco: 2 commits signed off\n", "")


@pytest.mark.usefixtures("tree")
def test_nothing_ahead_counts_none(capfd: pytest.CaptureFixture[str]) -> None:
    """The default branch itself has no commits to judge."""
    assert judged(capfd) == (0, "lint:dco: 0 commits signed off\n", "")


def test_a_commit_without_the_authors_sign_off_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Another person's sign-off is not the author's."""
    sha = tree.commit("fix: planted\n\nSigned-off-by: Other <other@example.invalid>\n")
    assert judged(capfd) == (1, "", f"{MISSING} {sha[:8]}\n{FIX}")


def test_every_unsigned_commit_is_named_in_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two unsigned commits around a signed one: both named, newest first."""
    first = tree.commit("fix: one\n")
    tree.commit(f"fix: two\n\n{SIGN_OFF}\n")
    third = tree.commit("fix: three\n")
    assert judged(capfd) == (1, "", f"{MISSING} {third[:8]} {first[:8]}\n{FIX}")


def test_the_address_is_matched_as_fixed_text(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`a+b@` as a pattern matches `aab@`; as text it does not."""
    sha = tree.commit(
        "fix: planted\n\nSigned-off-by: A <aab@example.invalid>\n",
        "--author=A <a+b@example.invalid>",
    )
    assert judged(capfd) == (1, "", f"{MISSING} {sha[:8]}\n{FIX}")


def test_the_address_outside_a_trailer_does_not_count(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The address in prose, or a trailer not at a line's start, is no sign-off."""
    sha = tree.commit(
        f"fix: planted\n\nwritten by <{support.IDENTITY_EMAIL}>\n {SIGN_OFF}\n"
    )
    assert judged(capfd) == (1, "", f"{MISSING} {sha[:8]}\n{FIX}")


def test_a_synthetic_merge_judges_its_second_parent(
    tree: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The merge GitHub mints carries no sign-off, and is not judged."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    tree.commit(f"fix: branch\n\n{SIGN_OFF}\n")
    tree.git("checkout", "-q", "-b", "merge", "origin/main")
    tree.commit("chore: moved main\n")
    tree.git("merge", "-q", "--no-ff", "--no-edit", "feature")
    assert judged(capfd) == (0, "lint:dco: 1 commits signed off\n", "")


def test_a_branch_that_merged_main_in_is_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """With no event, a two-parent HEAD is the developer's own (#3156)."""
    unsigned = tree.commit("fix: branch\n")
    tree.git("checkout", "-q", "-b", "main", "origin/main")
    tree.commit("chore: moved main\n")
    tree.git("update-ref", "refs/remotes/origin/main", "HEAD")
    tree.git("checkout", "-q", "feature")
    tree.git("merge", "-q", "--signoff", "-m", "chore: merge main", "origin/main")
    assert judged(capfd) == (1, "", f"{MISSING} {unsigned[:8]}\n{FIX}")


def test_no_origin_main_is_skipped(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """A clone with no default branch to read from skips, by name."""
    tree.git("update-ref", "-d", "refs/remotes/origin/main")
    tree.commit("fix: unsigned\n")
    said = flushed()
    assert judged(capfd) == (0, "", "")
    assert said.at == [said.getvalue()] == ["lint:dco: no origin/main, skipped\n"]


def test_the_base_given_is_judged_from(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--base` stands in for origin/main, which need not exist (#3546)."""
    tree.git("update-ref", "-d", "refs/remotes/origin/main")
    tree.commit("fix: before the base\n")
    base = tree.commit("fix: the base\n")
    unsigned = tree.commit("fix: after the base\n")
    red = (1, "", f"{MISSING} {unsigned[:8]}\n{FIX}")
    assert judged(capfd, "--base", base) == red


def test_a_base_with_every_commit_signed_off_after_it_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The commits up to the base are not the change's."""
    base = tree.commit("fix: the base\n")
    tree.commit(f"fix: planted\n\n{SIGN_OFF}\n")
    said = "lint:dco: 1 commits signed off\n"
    assert judged(capfd, "--base", base) == (0, said, "")


@pytest.mark.usefixtures("tree")
@pytest.mark.parametrize("base", ["f" * 40, ""], ids=["absent", "empty"])
def test_a_base_the_checkout_does_not_hold_is_refused(
    base: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """No skip, and no empty range read as nothing to judge (#3546)."""
    said = f"the base {base!r} is not in the checkout, so no commit was judged"
    assert judged(capfd, "--base", base) == (1, "", f"{TASK}: {said}\n")


def test_a_sign_off_alone_in_the_subject_counts(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The whole message is read, its subject line too (#1872)."""
    tree.commit(f"{SIGN_OFF}\n\nThe body names no one.\n")
    assert judged(capfd) == (0, "lint:dco: 1 commits signed off\n", "")


def test_a_file_at_origin_main_is_not_the_ref(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A path named like the base is no base: the lint skips (#1872)."""
    tree.git("update-ref", "-d", "refs/remotes/origin/main")
    (tree.dir / "origin").mkdir()
    (tree.dir / "origin" / "main").write_text("")
    assert judged(capfd) == (0, "lint:dco: no origin/main, skipped\n", "")


def test_a_failing_git_ends_the_run(tree: Tree) -> None:
    """A branch with no commit yet: git's refusal is raised, never a pass."""
    tree.git("checkout", "-q", "--orphan", "unborn")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the commits ahead of origin/main \(exit 128\): ",
    ):
        dco.main([])


def test_a_git_that_cannot_answer_is_never_the_skip(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unreadable config is not `no origin/main`: red, in git's words."""
    with (tree.dir / ".git" / "config").open("a") as config:
        config.write("[core\n")
    assert launcher.ended(lambda: dco.main([])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(
        f"{TASK}: git could not say whether refs/remotes/origin/main exists"
        " (exit 128): fatal: bad config line "
    ), err


@pytest.mark.parametrize(
    ("held", "said"),
    [
        pytest.param(
            "",
            "say whether refs/remotes/origin/main exists (exit 1): error: ",
            id="no id",
        ),
        pytest.param(
            f"{'01' * 20}\n",
            "list the commits ahead of origin/main (exit 128): fatal: ",
            id="no such object",
        ),
    ],
)
def test_a_broken_origin_main_is_red_in_gits_words(
    held: str, said: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A ref that is there and leads nowhere is not `no origin/main` (#2803)."""
    (tree.dir / ".git" / "refs" / "remotes" / "origin" / "main").write_text(held)
    assert launcher.ended(lambda: dco.main([])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(f"{TASK}: git could not {said}"), err


@pytest.mark.usefixtures("tree")
def test_a_commit_git_cannot_read_is_named() -> None:
    """The sha asked after is in the refusal; it is never "unsigned"."""
    absent = "f" * 40
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not read {absent} \(exit 128\): fatal: ",
    ):
        dco.signed_off(absent)
