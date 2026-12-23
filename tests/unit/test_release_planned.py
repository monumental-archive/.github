"""Table tests for lint:release-planned and its helper (#1472, #2191).

Canon v1.69.3's Release PR sat in the merge queue behind four pull
requests. The queue squashed it on top of them, and its changelog,
written before they landed, names none of them. `belt release-pr open`
writes `Planned-At: <sha>` into the Release PR body, which the squash
carries into the release commit; the lint reds a release commit whose
parent is not that sha, so the queue removes it before it lands.

The trailer's read and its judgment are belt/release_planned.py. Its
rows call `main` in this process, in a real git history, ended as the
launcher ends it, and assert the exit status and the whole of stdout
and stderr (#650). The row that runs the task's own file is
tests/repo/test_release_planned.py's. The `planned`
rows are the gate's plan job asking whether a merge group's head is a
release commit, which is when its triage runs (#2727).
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, release_planned, tracked
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

NAME = "lint:release-planned"
REMEDY = "  the Release PR is regenerated on the next push (#1472)\n"

# The release commit's message as the squash writes it: subject, the
# Release PR body, then the trailer the body ends with.
RELEASE = "chore: release v1.0.0 (#9)\n\nMerging this PR is the commitment point.\n"


class History:
    """A scratch repository whose commits a row builds one at a time."""

    def __init__(
        self,
        root: Path,
        *,
        env: support.Env,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Initialise an empty repository at `root`."""
        self.root = root
        self.capfd = capfd
        self.env = env()
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        """Run git in the repository.

        Returns:
            Its stdout, stripped.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, message: str) -> str:
        """Commit with `message`, no hooks.

        Returns:
            The new commit's sha.

        """
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)
        return self.git("rev-parse", "HEAD")

    def release(self, planned: str) -> None:
        """Commit a release planned at `planned`."""
        self.commit(f"{RELEASE}\nPlanned-At: {planned}\n")

    def judged(self, *argv: str) -> tuple[int, str, str]:
        """Call the helper at HEAD, ended as the launcher ends it.

        Returns:
            Its status, stdout and stderr.

        """
        status = launcher.ended(lambda: release_planned.main(list(argv)))
        out, err = self.capfd.readouterr()
        return status, out, err


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(NAME)


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def repo(
    tmp_path: Path,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> History:
    """Give each row an empty repository, the helper run in it.

    Returns:
        The row's History.

    """
    root = tmp_path.resolve()
    monkeypatch.chdir(root)
    return History(root, env=env, capfd=capfd)


@pytest.fixture
def planned(repo: History) -> str:
    """Commit the default-branch commit a release is planned at.

    Returns:
        Its sha.

    """
    return repo.commit("fix: the commit the release was planned at")


def test_a_release_on_its_planned_commit_is_green(repo: History, planned: str) -> None:
    """Planned-At equals HEAD^: nothing landed in between."""
    repo.release(planned)
    assert repo.judged() == (
        0,
        f"{NAME}: the release lands on {planned}, where it was planned\n",
        "",
    )


def test_a_release_three_commits_past_its_plan_is_red(
    repo: History, planned: str
) -> None:
    """Three pull requests landed ahead of it in the queue: red, by count."""
    parent = [repo.commit(f"fix: queued ahead {n}") for n in range(3)][-1]
    repo.release(planned)
    assert repo.judged() == (
        1,
        "",
        f"{NAME}: the release was planned at {planned} but lands on {parent}:\n"
        "  3 commits would ship without release notes;\n" + REMEDY,
    )


def test_one_commit_past_its_plan_is_named_in_the_singular(
    repo: History, planned: str
) -> None:
    """One pull request ahead of it: "1 commit", seen live on #1476."""
    parent = repo.commit("fix: queued ahead")
    repo.release(planned)
    assert repo.judged() == (
        1,
        "",
        f"{NAME}: the release was planned at {planned} but lands on {parent}:\n"
        "  1 commit would ship without release notes;\n" + REMEDY,
    )


def test_the_trailer_amid_other_trailers_is_read(repo: History, planned: str) -> None:
    """The squash appends its own trailers after the body's."""
    repo.commit(
        f"{RELEASE}\nPlanned-At: {planned}\n"
        "Signed-off-by: bot <1+bot@users.noreply.github.com>\n"
    )
    assert repo.judged() == (
        0,
        f"{NAME}: the release lands on {planned}, where it was planned\n",
        "",
    )


def test_an_earlier_releases_trailer_is_not_read(repo: History) -> None:
    """Only HEAD's message is judged, never a release before it."""
    first = repo.commit("fix: the first plan")
    repo.release(first)
    planned = repo.commit("fix: the second plan")
    repo.release(planned)
    assert repo.judged() == (
        0,
        f"{NAME}: the release lands on {planned}, where it was planned\n",
        "",
    )


def test_a_trailer_on_the_subject_line_is_read(repo: History, planned: str) -> None:
    """Every line of HEAD's message is read, as the task's skip reads it."""
    repo.commit(f"Planned-At: {planned}")
    assert repo.judged() == (
        0,
        f"{NAME}: the release lands on {planned}, where it was planned\n",
        "",
    )


def test_a_trailer_that_is_not_a_full_sha_is_red(repo: History, planned: str) -> None:
    """A short or garbled trailer is never read as a match or a skip."""
    repo.release(planned[:12])
    assert repo.judged() == (
        1,
        "",
        (
            f"{NAME}: HEAD's Planned-At trailer is not one full commit sha:\n"
            f"  Planned-At: {planned[:12]}\n"
        ),
    )


def test_two_trailers_are_red_with_both_named(repo: History, planned: str) -> None:
    """Two plans, even one of them right, are not one plan."""
    repo.commit(f"{RELEASE}\nPlanned-At: {planned}\nPlanned-At: {'e' * 40}\n")
    assert repo.judged() == (
        1,
        "",
        (
            f"{NAME}: HEAD's Planned-At trailer is not one full commit sha:\n"
            f"  Planned-At: {planned}\n"
            f"  Planned-At: {'e' * 40}\n"
        ),
    )


def test_a_plan_missing_from_the_checkout_is_red_by_name(
    repo: History, planned: str
) -> None:
    """An unknown planned commit still reds, saying it is not here."""
    absent = "f" * 40
    repo.release(absent)
    assert repo.judged() == (
        1,
        "",
        (
            f"{NAME}: the release was planned at {absent} but lands on {planned}:\n"
            f"  commits ({absent} is not in this checkout) would ship"
            " without release notes;\n" + REMEDY
        ),
    )


def test_a_release_with_no_parent_is_red(repo: History) -> None:
    """A root commit, or a checkout too shallow for HEAD^, cannot be judged."""
    absent = "f" * 40
    repo.release(absent)
    assert repo.judged() == (
        1,
        "",
        (f"{NAME}: HEAD has no parent in this checkout; it was planned at {absent}\n"),
    )


def test_a_release_off_its_plan_raises_the_refusal(repo: History, planned: str) -> None:
    """Off its plan: one `findings.RefusedError`, its words and status 1."""
    parent = repo.commit("fix: queued ahead")
    repo.release(planned)
    with pytest.raises(findings.RefusedError) as refused:
        release_planned.main([])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        f"the release was planned at {planned} but lands on {parent}:",
        "",
        1,
    )
    assert refused.value.detail == (
        "1 commit would ship without release notes;",
        "the Release PR is regenerated on the next push (#1472)",
    )


def test_a_bad_trailer_and_no_parent_raise_a_refusal_each(repo: History) -> None:
    """Both said in one run: a group of two refusals, in order."""
    repo.release("f" * 12)
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        release_planned.main([])
    assert raised.value.message == "the release commit cannot be judged"
    assert [
        (str(refused), refused.detail, refused.status)
        for refused in raised.value.exceptions
        if isinstance(refused, findings.RefusedError)
    ] == [
        (
            "HEAD's Planned-At trailer is not one full commit sha:",
            (f"Planned-At: {'f' * 12}",),
            1,
        ),
        ("HEAD has no parent in this checkout", (), 1),
    ]


def test_a_bad_trailer_and_no_parent_are_both_red(repo: History) -> None:
    """A root commit with a short trailer names both, then reds once."""
    repo.release("f" * 12)
    assert repo.judged() == (
        1,
        "",
        (
            f"{NAME}: HEAD's Planned-At trailer is not one full commit sha:\n"
            f"  Planned-At: {'f' * 12}\n"
            f"{NAME}: HEAD has no parent in this checkout\n"
        ),
    )


def test_the_help_says_what_the_command_judges(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, the description and the mode; argv is the one read."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as exited:
        release_planned.main(["--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt release-planned [-h] [planned]",
        "",
        "A release commit lands on the commit it was planned at",
    ]
    assert "  planned     print release=true or release=false, for GITHUB_OUTPUT" in (
        out.splitlines()
    )


def test_a_word_that_is_not_a_mode_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The one mode is `planned`: anything else is argparse's usage error."""
    with pytest.raises(SystemExit) as exited:
        release_planned.main(["extra"])
    _out, err = capfd.readouterr()
    assert (exited.value.code, err.splitlines()[-1]) == (
        support.USAGE,
        (
            "belt release-planned: error: argument planned: invalid choice: 'extra'"
            " (choose from 'planned')"
        ),
    )


def test_a_commit_without_the_trailer_is_skipped(repo: History) -> None:
    """Every commit that is not a release commit skips clean, by name."""
    repo.commit("fix: an ordinary pull request")
    assert repo.judged() == (
        0,
        f"{NAME}: HEAD carries no Planned-At trailer, not a release commit, skipped\n",
        "",
    )


def test_a_checkout_with_no_head_is_skipped(repo: History) -> None:
    """A repository with no commit yet skips clean, by name."""
    assert repo.judged() == (0, f"{NAME}: no HEAD commit, skipped\n", "")


@pytest.mark.parametrize("mode", [[], ["planned"]], ids=["lint", "planned"])
def test_a_repository_git_cannot_read_is_never_no_release(
    mode: list[str], repo: History, planned: str
) -> None:
    """An unreadable config: red in git's words, never a skip or release=false."""
    repo.release(planned)
    with (repo.root / ".git" / "config").open("a") as config:
        config.write("[core\n")
    status, out, err = repo.judged(*mode)
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{NAME}: git could not say whether HEAD is on a branch (exit 128):"
        " fatal: bad config line "
    ), err


def test_a_branch_whose_commit_is_gone_is_never_no_release(
    repo: History, planned: str
) -> None:
    """The branch is there and leads nowhere: red, no skip for "no HEAD"."""
    repo.release(planned)
    (repo.root / ".git" / "refs" / "heads" / "main").write_text(f"{'01' * 20}\n")
    status, out, err = repo.judged()
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{NAME}: git could not read HEAD's message (exit 128): fatal: "
    ), err


def test_commits_git_cannot_count_are_refused(planned: str) -> None:
    """A parent the checkout does not hold: git's words, never a number."""
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not count the commits past the plan \(exit 128\): fatal: ",
    ):
        release_planned.between(planned, "f" * 40)


# The plan job's question (#2727): is the merge group's head a release
# commit? Any Planned-At line makes it one; whether that line is right
# is the lint's to judge, in the same gate.
def test_planned_says_a_release_commit_is_one(repo: History, planned: str) -> None:
    """HEAD with one Planned-At trailer: release=true."""
    repo.release(planned)
    assert repo.judged("planned") == (0, "release=true\n", "")


def test_planned_says_any_other_commit_is_not(repo: History) -> None:
    """HEAD without the trailer: release=false."""
    repo.commit("fix: an ordinary pull request")
    assert repo.judged("planned") == (0, "release=false\n", "")


def test_planned_says_no_head_is_not_a_release(repo: History) -> None:
    """A repository with no HEAD: release=false, and no failure."""
    assert repo.judged("planned") == (0, "release=false\n", "")
