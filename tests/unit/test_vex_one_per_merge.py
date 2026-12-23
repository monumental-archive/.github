"""Table tests for `lint:vex-one-per-merge` (#1603).

Two VEX decisions in one pull request went green through the gate and
reddened main on the push, when `vex-attest.yml` refused them (#1551).
Each row plants a git tree with an `origin/main` and a branch ahead of
it, stands in it as the task does, and calls the command's `main` in
this process.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import tracked, vex_one_per_merge

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


TASK = "lint:vex-one-per-merge"
SENTENCE = vex_one_per_merge.SENTENCE
A = "security/vex/RUSTSEC-0000-0001.openvex.json"
B = "security/vex/RUSTSEC-0000-0002.openvex.json"
C = "security/vex/RUSTSEC-0000-0003.openvex.json"
README = "security/vex/README.md"


class Tree:
    """A planted repository with a default branch to diverge from."""

    def __init__(self, root: Path, *, env: support.Env) -> None:
        """Make the repository under `root`."""
        self.dir = root / "repo"
        self.dir.mkdir()
        self.env = env(root / "home")
        self.git("init", "-q", "-b", "feature")

    def git(self, *args: str) -> str:
        """Run git in the tree.

        Returns:
            git's standard output.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.dir,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit(self, *names: str, remove: tuple[str, ...] = ()) -> None:
        """Write each named file with fresh content, then commit."""
        for name in names:
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text() if path.exists() else ""
            path.write_text(old + "x\n")
        self.git("add", "-A", "--", *names)
        if remove:
            self.git("rm", "-q", "--", *remove)
        self.git("commit", "-q", "--allow-empty", "-m", "change")

    def mark_main(self) -> None:
        """Point origin/main at HEAD: everything so far is the default branch."""
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def task_env(self, event: str) -> dict[str, str]:
        """Build the environment the task hands the helper.

        Returns:
            The environment, with the CI event when there is one.

        """
        return {**self.env, **({"GITHUB_EVENT_NAME": event} if event else {})}

    def enter(self, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
        """Stand in the tree under `env`, as a step calls the helper (#1697)."""
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.dir)


@pytest.fixture
def tree(tmp_path: Path, env: support.Env) -> Tree:
    """Plant a tree whose default branch holds one decision.

    Returns:
        The tree.

    """
    planted = Tree(tmp_path, env=env)
    planted.commit(A, README)
    planted.mark_main()
    return planted


def test_one_changed_decision_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new decision alone is green and counted."""
    tree.commit(B)
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "1 VEX decision(s) changed ahead of origin/main" in out


def test_two_are_red_naming_both(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two decisions over two commits: red, with the sentence and both files."""
    tree.commit(B)
    tree.commit(A)
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 1, out
    assert f"{TASK}: {SENTENCE}:" in err
    assert f"  {A}\n" in err
    assert f"  {B}\n" in err


def test_a_non_decision_file_is_not_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The README beside one decision changes nothing about the count."""
    tree.commit(B, README)
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "1 VEX decision(s) changed" in out


def test_a_deletion_is_not_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing a decision signs nothing, so it does not count."""
    tree.commit(remove=(A,))
    tree.commit(B)
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "1 VEX decision(s) changed" in out


def test_a_rename_is_counted_at_its_new_name(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A decision moved to a new name, beside another, is two."""
    tree.git("mv", A, C)
    tree.commit(B)
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 1, out
    assert f"  {B}\n" in err
    assert f"  {C}\n" in err


def test_main_moving_on_is_not_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A decision main gained after the branch point is not the branch's."""
    tree.commit(B)
    tree.git("switch", "-q", "-c", "main", "origin/main")
    tree.commit(C)
    tree.mark_main()
    tree.git("switch", "-q", "feature")
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "1 VEX decision(s) changed" in out


def test_a_merge_commit_reads_its_second_parent(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a pull request's synthetic merge, the branch's commits are judged."""
    tree.commit(B)
    tree.commit(C)
    tree.git("switch", "-q", "--detach", "origin/main")
    tree.git("merge", "-q", "--no-ff", "-m", "merge", "feature")
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 1, out
    assert f"  {B}\n" in err
    assert f"  {C}\n" in err


def test_a_merge_onto_a_newer_main_judges_the_branch_alone(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The merge's first parent is past origin/main: its decision is not counted.

    Read from HEAD, the range would hold main's new decision and the
    branch's, two, and red a branch that changed one.
    """
    tree.commit(B)
    tree.git("switch", "-q", "--detach", "origin/main")
    tree.commit(C)
    tree.git("merge", "-q", "--no-ff", "-m", "merge", "feature")
    tree.enter(monkeypatch, tree.task_env(""))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 1 VEX decision(s) changed ahead of origin/main\n"


def test_the_default_branch_itself_skips_by_name(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """Nothing ahead of origin/main skips, whatever main holds."""
    tree.commit(B, C)
    tree.mark_main()
    tree.enter(monkeypatch, tree.task_env(""))
    said = flushed()
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    skipped = "nothing ahead of origin/main (the default branch itself), skipped"
    assert said.at == [said.getvalue()] == [f"{TASK}: {skipped}\n"]


def test_a_merge_group_skips_by_name(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """A group's range holds the entries queued ahead, so it is not judged."""
    tree.commit(B)
    tree.commit(C)
    tree.enter(monkeypatch, tree.task_env("merge_group"))
    said = flushed()
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    skipped = (
        "judged on the pull request: a merge group's range also"
        " holds the entries queued ahead of it, skipped"
    )
    assert said.at == [said.getvalue()] == [f"{TASK}: {skipped}\n"]


def test_the_same_tree_is_red_on_a_pull_request(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tree the merge-group row skips is red as a pull request."""
    tree.commit(B)
    tree.commit(C)
    tree.enter(monkeypatch, tree.task_env("pull_request"))
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 1, out
    assert f"{TASK}: {SENTENCE}:" in err
    assert f"  {B}\n" in err
    assert f"  {C}\n" in err


def test_no_origin_main_skips_by_name(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """A clone with no default branch to diverge from skips."""
    tree.git("update-ref", "-d", "refs/remotes/origin/main")
    tree.enter(monkeypatch, tree.task_env(""))
    said = flushed()
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    assert said.at == [said.getvalue()] == [f"{TASK}: no origin/main, skipped\n"]


def test_an_origin_main_naming_no_object_is_not_the_skip(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ref is there and leads nowhere: refused, never `no origin/main`."""
    tree.enter(monkeypatch, tree.task_env(""))
    ref = tree.dir / ".git" / "refs" / "remotes" / "origin" / "main"
    ref.write_text(f"{'01' * 20}\n")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the commits ahead of origin/main \(exit 128\): ",
    ):
        vex_one_per_merge.main([])


def test_a_git_that_fails_ends_the_task(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A range git cannot read raises; it is never read as no decisions."""
    tree.enter(monkeypatch, tree.task_env(""))
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the decisions changed \(exit 128\): ",
    ):
        vex_one_per_merge.changed("origin/main...no-such-branch")


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        vex_one_per_merge.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt vex-one-per-merge [-h]",
        "",
        "Refuse a pull request that changes more than one VEX decision (#1603).",
    ]


# A tree that keeps no decisions has nothing to judge.
def test_none_tracked_skips_by_name(
    tmp_path: Path,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """Only a README under security/vex/ skips, by name."""
    tree = Tree(tmp_path, env=env)
    tree.commit(README)
    tree.mark_main()
    tree.commit(README)
    tree.enter(monkeypatch, tree.task_env(""))
    said = flushed()
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    assert (
        said.at == [said.getvalue()] == [f"{TASK}: no VEX decisions tracked, skipped\n"]
    )
