"""lint:release-stub on planted text alone, belt/release_stub.py (#2191, #2706).

Each row plants caller stubs of its own in a git tree, stands in it
with the canon's identity planted as the package's tree, and calls the
command, or `broken`, in this process: the green line, the order the
faults are named in, a stub judged after one that is missing, one yq
cannot read or one not of a workflow's shape, the skip (no release.yml
tracked) and the refusals (no identity, an
argument). The rows on the canon's own stubs and the task's own file are
tests/repo/test_release_stub.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import identity, launcher, release_stub
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


TASK = "lint:release-stub"
RELEASE = ".github/workflows/release.yml"
PUBLISH = ".github/workflows/publish.yml"
CANON = "monumental-archive/.github"
SHA = "8dbf48380cd738d173b6f2aa99565b2bcb5a08ee"
STUBS_REMEDY = (
    "  give each a table in .github/canon.toml and run mise run"
    " fix:canon-files; the publish.yml filename is load-bearing"
)
NO_CHANGELOG = [
    "lint:release-stub: versioned repo with no tracked root CHANGELOG.md",
    (
        f"  copy scaffold/CHANGELOG.md from {CANON};"
        " the release path derives its notes into it"
    ),
]


def caller(uses: str) -> str:
    """Return a caller stub whose one job calls `uses`.

    Returns:
        The planted workflow text.

    """
    return f"on:\n  push:\njobs:\n  release:\n    uses: {uses}\n"


class Tree:
    """A planted repository, the working directory."""

    def __init__(self, root: Path, track: support.Track) -> None:
        """Hold the tree and its tracker."""
        self.root = root
        self.track = track

    def plant(self, name: str, text: str) -> None:
        """Write one file and track the tree."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.track(self.root)


@pytest.fixture
def tree(
    tmp_path_factory: pytest.TempPathFactory,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Give a row a tree to stand in and a canon tree declaring the canon.

    Returns:
        The row's tree.

    """
    as_task(TASK)
    canon = tmp_path_factory.mktemp("canon")
    (canon / "security").mkdir()
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    root = tmp_path_factory.mktemp("tree")
    monkeypatch.chdir(root)
    return Tree(root, track)


def test_no_release_yml_tracked_is_skipped_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No release.yml tracked, a publish.yml beside: the task's skip, 0 (#2706)."""
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@main"))
    assert release_stub.main([]) == 0
    assert capfd.readouterr() == (
        "lint:release-stub: no release.yml, not a versioned repo, skipped\n",
        "",
    )


def test_an_untracked_release_yml_is_no_versioned_repo(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A release.yml on disk that git does not track: skipped (#2013)."""
    tree.plant("README.md", "x\n")
    (tree.root / RELEASE).parent.mkdir(parents=True)
    (tree.root / RELEASE).write_text(caller("x"))
    assert release_stub.main([]) == 0
    assert capfd.readouterr().out == (
        "lint:release-stub: no release.yml, not a versioned repo, skipped\n"
    )


def test_pinned_stubs_and_a_changelog_are_green(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both stubs pinned to the canon, a tracked changelog: one line, 0."""
    tree.plant(RELEASE, caller(f"{CANON}/.github/workflows/release.yml@{SHA}"))
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@{SHA}"))
    tree.plant("CHANGELOG.md", "# Changelog\n")
    assert release_stub.main([]) == 0
    assert capfd.readouterr() == ("lint:release-stub: ok\n", "")


def test_a_missing_changelog_alone_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both stubs pinned, no changelog: its one finding, 1."""
    tree.plant(RELEASE, caller(f"{CANON}/.github/workflows/release.yml@{SHA}"))
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@{SHA}"))
    assert release_stub.main([]) == 1
    out, err = capfd.readouterr()
    assert (out, err.splitlines()) == ("", NO_CHANGELOG)


def test_both_broken_stubs_are_named_in_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A broken release.yml and a missing publish.yml are one finding."""
    tree.plant(RELEASE, caller(f"{CANON}/.github/workflows/release.yml@main"))
    tree.plant("CHANGELOG.md", "# Changelog\n")
    assert release_stub.main([]) == 1
    assert capfd.readouterr() == (
        "",
        (
            "lint:release-stub: versioned repo with broken release stubs:"
            f" {RELEASE}(no pinned org uses) {PUBLISH}(missing)\n{STUBS_REMEDY}\n"
        ),
    )


def test_a_missing_release_stub_does_not_end_the_judging(tree: Tree) -> None:
    """With release.yml missing, publish.yml is still judged after it."""
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@main"))
    assert release_stub.broken(CANON) == (
        [f"{RELEASE}(missing)", f"{PUBLISH}(no pinned org uses)"],
        [],
    )


def test_an_orchestrator_does_not_end_the_judging(tree: Tree) -> None:
    """A release.yml declaring workflow_call is no stub; publish.yml is judged."""
    tree.plant(RELEASE, "on: workflow_call\njobs:\n  release:\n    runs-on: x\n")
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@main"))
    assert release_stub.broken(CANON) == ([f"{PUBLISH}(no pinned org uses)"], [])


def test_an_unreadable_stub_hides_neither_stub_nor_changelog(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A release.yml yq refuses, a tagged publish.yml, no changelog: all said."""
    tree.plant(RELEASE, "on: [\n")
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@v1.79.2"))
    assert release_stub.main([]) == 2
    out, err = capfd.readouterr()
    assert out == ""
    lines = err.splitlines()
    assert lines[0].startswith(f"lint:release-stub: {RELEASE}: "), err
    rest = [
        (
            "lint:release-stub: versioned repo with broken release stubs:"
            f" {PUBLISH}(no pinned org uses)"
        ),
        STUBS_REMEDY,
        *NO_CHANGELOG,
    ]
    assert lines[-len(rest) :] == rest, err


@pytest.mark.parametrize(
    ("text", "said"),
    [
        pytest.param("on: 1\njobs: {}\n", "on is not an object", id="on"),
        pytest.param("on: push\njobs: []\n", "jobs is not an object", id="jobs"),
    ],
)
def test_a_stub_of_no_workflows_shape_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str], text: str, said: str
) -> None:
    """The refusal names the stub, exit 2, and publish.yml is judged after it."""
    tree.plant(RELEASE, text)
    tree.plant(PUBLISH, caller(f"{CANON}/.github/workflows/publish.yml@main"))
    tree.plant("CHANGELOG.md", "# Changelog\n")
    status = launcher.ended(lambda: release_stub.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (release_stub.EXIT_ERROR, "")
    assert err.splitlines() == [
        f"{TASK}: {RELEASE}: {said}",
        (
            f"{TASK}: versioned repo with broken release stubs:"
            f" {PUBLISH}(no pinned org uses)"
        ),
        STUBS_REMEDY,
    ]


def test_no_identity_is_the_launchers_finding(
    tree: Tree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    tree.plant(RELEASE, caller(f"{CANON}/.github/workflows/release.yml@main"))
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    assert launcher.ended(lambda: release_stub.main([])) == 1
    declaration = tmp_path / "security" / "identity.toml"
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: {declaration} missing — a tree carrying the belt owes the"
            " identity declaration (#579)\n"
        ),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's usage error."""
    with pytest.raises(SystemExit) as exited:
        release_stub.main(["extra"])
    assert exited.value.code == support.USAGE
    _out, err = capfd.readouterr()
    assert (
        err.splitlines()[-1]
        == "belt release-stub: error: unrecognized arguments: extra"
    )
