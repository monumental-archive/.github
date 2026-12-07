"""Table tests for lint:release-stub (#742, #858, #2191).

The judgment is belt/release_stub.py. Every row but two calls its
`main` in this process, in a planted repository, and asserts the exit
status and the whole of stdout and stderr: one row per message, and
one per way a stub is read (a call in a comment, a call to the other
stub's workflow, a tag instead of a SHA, another owner). The green rows
plant the canon's own orchestrators and its workflow templates, the
stubs a versioned repository copies, so neither can drift from the
lint. Two rows run the task's own file: the skip when no release.yml
is tracked, and a green tree end to end.
"""

import re
import subprocess
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import release_stub, tracked
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:release-stub"
RELEASE = ".github/workflows/release.yml"
PUBLISH = ".github/workflows/publish.yml"
CANON = "monumental-archive/.github"
SHA = "8dbf48380cd738d173b6f2aa99565b2bcb5a08ee"
TEMPLATES = support.CANON / "workflow-templates"
FLOWS = support.CANON / ".github" / "workflows"
STUB_RELEASE = (TEMPLATES / "release.yml").read_text()
STUB_PUBLISH = (TEMPLATES / "publish.yml").read_text()
CANON_RELEASE = (FLOWS / "release.yml").read_text()
CANON_PUBLISH = (FLOWS / "publish.yml").read_text()
OK = ["lint:release-stub: ok"]
STUBS_REMEDY = (
    f"  copy scaffold/ from {CANON}; the publish.yml filename is load-bearing"
)
CHANGELOG_REMEDY = (
    f"  copy scaffold/CHANGELOG.md from {CANON};"
    " the release path derives its notes into it"
)
NO_CHANGELOG = [
    "lint:release-stub: versioned repo with no tracked root CHANGELOG.md",
    CHANGELOG_REMEDY,
]
BROKEN = "lint:release-stub: versioned repo with broken release stubs:"
UNANSWERED = (
    rf"^git could not say whether {re.escape(RELEASE)} is tracked \(exit 128\):"
    " fatal: not a git repository"
)
NO_BELT = (
    "lint:release-stub: ORG_CANON_DIR unset — no belt"
    " (CI: MISE_GLOBAL_CONFIG_FILE; local: lefthook run post-checkout)"
)


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


def broken(*faults: str) -> list[str]:
    """Build the broken-stubs finding.

    Returns:
        Its stderr lines.

    """
    return [f"{BROKEN} {' '.join(faults)}", STUBS_REMEDY]


def caller(uses: str) -> str:
    """Return a caller stub whose one job calls `uses`.

    Returns:
        The planted workflow text.

    """
    return f"on:\n  push:\njobs:\n  release:\n    uses: {uses}\n"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@dataclass(frozen=True)
class Tree:
    """A planted repository; the lint's verdict on it."""

    root: Path
    track: support.Track
    run_task: Callable[[Path], subprocess.CompletedProcess[str]]
    capfd: pytest.CaptureFixture[str]
    monkeypatch: pytest.MonkeyPatch

    def plant(self, name: str, text: str) -> None:
        """Write one file, untracked until `judged` or `task` tracks the tree."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def versioned(self) -> None:
        """Plant the archetype as a repository copies it: both stubs, a changelog."""
        self.plant(RELEASE, STUB_RELEASE)
        self.plant(PUBLISH, STUB_PUBLISH)
        self.plant("CHANGELOG.md", "# Changelog\n")

    def task(self) -> subprocess.CompletedProcess[str]:
        """Track the tree, then run the task's own file in it.

        Returns:
            The finished process.

        """
        self.track(self.root)
        return self.run_task(self.root)

    def stubs(self) -> tuple[list[str], list[str]]:
        """Track the tree, then judge its two stubs alone.

        Returns:
            What `broken` names: the broken stubs, then yq's refusals.

        """
        self.track(self.root)
        self.monkeypatch.chdir(self.root)
        return release_stub.broken(CANON)

    def judged(
        self, argv: list[str] | None = None, *, tracked: bool = True
    ) -> tuple[int, list[str], list[str]]:
        """Call the command in the planted tree, tracked unless told not.

        Returns:
            Its status, then its stdout and stderr lines.

        """
        if tracked:
            self.track(self.root)
        self.monkeypatch.chdir(self.root)
        status = release_stub.main(argv or [])
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()


@fixture
def run_task(
    env: support.Env, task_run: support.TaskRunner
) -> Callable[[Path], subprocess.CompletedProcess[str]]:
    """Give a row the task's own file, run as mise runs it in a tree.

    Returns:
        The runner.

    """
    environ = env(ORG_BELT_DIR=str(support.MISE), ORG_PYTHON=sys.executable)

    def run(root: Path) -> subprocess.CompletedProcess[str]:
        as_mise = task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=root,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


@fixture
def tree(
    tmp_path: Path,
    track: support.Track,
    run_task: Callable[[Path], subprocess.CompletedProcess[str]],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own tree.

    Returns:
        The row's tree.

    """
    return Tree(
        root=tmp_path,
        track=track,
        run_task=run_task,
        capfd=capfd,
        monkeypatch=monkeypatch,
    )


# The task's own file.
def test_no_release_yml_tracked_is_skipped_by_name(tree: Tree) -> None:
    """No release.yml tracked: not a versioned repo, the task says it skipped."""
    tree.plant(PUBLISH, STUB_PUBLISH)
    done = tree.task()
    same(done.returncode, 0, done.stderr)
    same(
        done.stdout.splitlines(),
        ["lint:release-stub: no release.yml, not a versioned repo, skipped"],
    )
    same(done.stderr, "")


def test_a_versioned_repo_is_green_through_the_task(tree: Tree) -> None:
    """The task hands the tree to the command, which passes the templates."""
    tree.versioned()
    done = tree.task()
    same(done.returncode, 0, done.stderr)
    same(done.stdout.splitlines(), OK)
    same(done.stderr, "")


# The shapes the lint passes.
@pytest.mark.parametrize(
    ("release", "publish"),
    [
        pytest.param(STUB_RELEASE, STUB_PUBLISH, id="the workflow templates"),
        pytest.param(CANON_RELEASE, CANON_PUBLISH, id="the canon's orchestrators"),
        pytest.param(
            caller(f"{CANON}/.github/workflows/release.yml@{SHA} # v1.0.0"),
            "on: push\njobs:\n  other:\n    runs-on: x\n"
            f"  publish:\n    uses: {CANON}/.github/workflows/publish.yml@{SHA}\n",
            id="the call in a later job",
        ),
    ],
)
def test_intact_stubs_pass(tree: Tree, release: str, publish: str) -> None:
    """Each shape the lint accepts is clean."""
    tree.plant(RELEASE, release)
    tree.plant(PUBLISH, publish)
    tree.plant("CHANGELOG.md", "# Changelog\n")
    status, out, err = tree.judged()
    same(status, 0, "\n".join(err))
    same(out, OK)
    same(err, [])


# One row per fault a stub can carry.
@pytest.mark.parametrize(
    ("publish", "fault"),
    [
        pytest.param(None, "missing", id="no publish.yml"),
        pytest.param(
            caller(f"{CANON}/.github/workflows/publish.yml@v1.79.2"),
            "no pinned org uses",
            id="a tag, not a SHA",
        ),
        pytest.param(
            caller(f"{CANON}/.github/workflows/publish.yml@{SHA[:39]}"),
            "no pinned org uses",
            id="a short SHA",
        ),
        pytest.param(
            caller(f"{CANON}/.github/workflows/release.yml@{SHA}"),
            "no pinned org uses",
            id="the other stub's workflow",
        ),
        pytest.param(
            caller(f"someone/.github/.github/workflows/publish.yml@{SHA}"),
            "no pinned org uses",
            id="another owner's workflow",
        ),
        pytest.param(
            caller(f"monumental-archiveX.github/.github/workflows/publish.yml@{SHA}"),
            "no pinned org uses",
            id="the canon's dot read as any character",
        ),
        pytest.param(
            "on: push\njobs:\n  publish:\n    runs-on: x\n"
            f"    # uses: {CANON}/.github/workflows/publish.yml@{SHA}\n",
            "no pinned org uses",
            id="the call only in a comment",
        ),
        pytest.param(
            caller(f"./.github/workflows/publish.yml # {SHA}"),
            "no pinned org uses",
            id="a local call",
        ),
        pytest.param("on: push\n", "no pinned org uses", id="no jobs"),
    ],
)
def test_a_broken_publish_stub_is_red(
    tree: Tree, publish: str | None, fault: str
) -> None:
    """A publish.yml missing, or calling no pinned canon publish.yml, is named."""
    tree.versioned()
    if publish is None:
        (tree.root / PUBLISH).unlink()
    else:
        tree.plant(PUBLISH, publish)
    status, out, err = tree.judged()
    same(status, release_stub.EXIT_RED)
    same(out, [])
    same(err, broken(f"{PUBLISH}({fault})"))


def test_both_broken_stubs_are_named_in_order(tree: Tree) -> None:
    """A broken release.yml and a missing publish.yml are one finding."""
    tree.plant(RELEASE, caller(f"{CANON}/.github/workflows/release.yml@main"))
    tree.plant("CHANGELOG.md", "# Changelog\n")
    status, out, err = tree.judged()
    same(status, release_stub.EXIT_RED)
    same(out, [])
    same(err, broken(f"{RELEASE}(no pinned org uses)", f"{PUBLISH}(missing)"))


def test_a_missing_release_stub_does_not_end_the_judging(tree: Tree) -> None:
    """With release.yml missing, publish.yml is still judged after it."""
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@main"))
    same(
        tree.stubs(),
        ([f"{RELEASE}(missing)", f"{PUBLISH}(no pinned org uses)"], []),
    )


def test_an_orchestrator_release_stub_does_not_end_the_judging(tree: Tree) -> None:
    """The canon's own release.yml is not judged; publish.yml after it is."""
    tree.plant(RELEASE, CANON_RELEASE)
    same(tree.stubs(), ([f"{PUBLISH}(missing)"], []))


def test_an_untracked_stub_is_missing(tree: Tree) -> None:
    """A publish.yml on disk that git does not track is no stub."""
    tree.plant(RELEASE, STUB_RELEASE)
    tree.plant("CHANGELOG.md", "# Changelog\n")
    tree.track(tree.root)
    tree.plant(PUBLISH, STUB_PUBLISH)
    status, out, err = tree.judged(tracked=False)
    same(status, release_stub.EXIT_RED)
    same(out, [])
    same(err, broken(f"{PUBLISH}(missing)"))


# The changelog.
@pytest.mark.parametrize("on_disk", [False, True], ids=["absent", "untracked"])
def test_no_tracked_changelog_is_red(tree: Tree, *, on_disk: bool) -> None:
    """A CHANGELOG.md absent, or on disk and untracked, is named."""
    tree.plant(RELEASE, STUB_RELEASE)
    tree.plant(PUBLISH, STUB_PUBLISH)
    tree.track(tree.root)
    if on_disk:
        tree.plant("CHANGELOG.md", "# Changelog\n")
    status, out, err = tree.judged(tracked=False)
    same(status, release_stub.EXIT_RED)
    same(out, [])
    same(err, NO_CHANGELOG)


def test_broken_stubs_and_no_changelog_are_two_findings(tree: Tree) -> None:
    """Both faults are named, the stubs first."""
    tree.plant(RELEASE, STUB_RELEASE)
    status, out, err = tree.judged()
    same(status, release_stub.EXIT_RED)
    same(out, [])
    same(err, [*broken(f"{PUBLISH}(missing)"), *NO_CHANGELOG])


# What the command cannot read.
def test_a_stub_yq_cannot_read_is_an_error(tree: Tree) -> None:
    """A tracked stub yq refuses is named, exit 2, never read as uncalled."""
    tree.versioned()
    tree.plant(PUBLISH, "on: [\n")
    status, out, err = tree.judged()
    same(status, release_stub.EXIT_ERROR)
    same(out, [])
    assert err, "no refusal printed"
    assert err[0].startswith(f"lint:release-stub: {PUBLISH}: "), err


def test_an_unreadable_stub_hides_neither_stub_nor_changelog(tree: Tree) -> None:
    """A release.yml yq refuses, a tagged publish.yml, no changelog: all said."""
    tree.plant(RELEASE, "on: [\n")
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@v1.79.2"))
    status, out, err = tree.judged()
    same(status, release_stub.EXIT_ERROR)
    same(out, [])
    assert err, "no refusal printed"
    assert err[0].startswith(f"lint:release-stub: {RELEASE}: "), err
    rest = [*broken(f"{PUBLISH}(no pinned org uses)"), *NO_CHANGELOG]
    same(err[-len(rest) :], rest, "\n".join(err))


def test_git_that_cannot_answer_is_an_error(tree: Tree) -> None:
    """Outside a repository git cannot say what is tracked: the one error."""
    tree.versioned()
    with pytest.raises(tracked.GitUnanswerableError, match=UNANSWERED):
        tree.judged(tracked=False)
    same(tree.capfd.readouterr(), ("", ""))


def test_an_unreadable_identity_is_refused(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No canon tree to read the identity from: identity's refusal, exit 1."""
    tree.versioned()
    monkeypatch.delenv("ORG_CANON_DIR")
    status, out, err = tree.judged()
    same(status, release_stub.EXIT_RED)
    same(out, [])
    same(err, [NO_BELT])


def test_an_argument_is_a_usage_error(tree: Tree) -> None:
    """The command takes no argument: argparse's usage error."""
    with pytest.raises(SystemExit) as exited:
        tree.judged(["extra"])
    same(exited.value.code, support.USAGE)
    _out, err = tree.capfd.readouterr()
    same(
        err.splitlines()[-1],
        "belt release-stub: error: unrecognized arguments: extra",
    )


def test_the_help_says_what_the_command_judges(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        tree.judged(["--help"], tracked=False)
    out, err = tree.capfd.readouterr()
    same((exited.value.code, err), (0, ""))
    same(
        out.splitlines()[:3],
        [
            "usage: belt release-stub [-h]",
            "",
            (
                "lint:release-stub: a versioned repo carries its release stubs"
                " and changelog."
            ),
        ],
    )
