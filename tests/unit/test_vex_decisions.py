"""Table tests for `belt vex-decisions`: what vex-attest signs (#2191).

Each row plants a git tree with decisions on its default branch, stands
in it as the plan step does, and calls the command in process, then
reads the arguments it wrote for stele and the workflow command it
printed. A push names a range and signs the one decision it changed;
a dispatch, or a before-sha that is no commit here, signs every tracked
decision the store does not hold.

Each row asserts the message, not just the exit status. The row that
reads vex-attest.yml's step is tests/repo/test_vex_decisions.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, vex_decisions, vex_one_per_merge
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

A = "security/vex/RUSTSEC-0000-0001.openvex.json"
B = "security/vex/RUSTSEC-0000-0002.openvex.json"
C = "security/vex/RUSTSEC-0000-0003.openvex.json"
README = "security/vex/README.md"
STORE = "o/r"
STATE = ["--unsigned-only", "--store", STORE]
TASK = "vex-decisions"
NO_RANGE = "::notice::no changed statements\n"
NO_STATE = "::notice::security/vex/ holds no decisions\n"
REFUSED = f"::error::{TASK}: {vex_one_per_merge.SENTENCE}\n"


class Tree:
    """A planted repository, and the file the command writes to."""

    def __init__(self, root: Path, *, env: support.Env) -> None:
        """Make the repository under `root`."""
        self.dir = root / "repo"
        self.dir.mkdir()
        self.out = root / "vex-args"
        self.env = env(root / "home")
        self.git("init", "-q", "-b", "main")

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

    def commit(self, *names: str, remove: tuple[str, ...] = ()) -> str:
        """Write each named file with fresh content, then commit.

        Returns:
            The commit before this one.

        """
        before = self.git("rev-parse", "HEAD").strip() if self.head() else ""
        for name in names:
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text() if path.exists() else ""
            path.write_text(old + "x\n")
        if names:
            self.git("add", "-A", "--", *names)
        if remove:
            self.git("rm", "-q", "--", *remove)
        self.git("commit", "-q", "--allow-empty", "-m", "change")
        return before

    def head(self) -> bool:
        """Say whether the tree has a commit yet.

        Returns:
            True once anything is committed.

        """
        return (
            subprocess.run(
                ["git", "rev-parse", "-q", "--verify", "HEAD"],
                cwd=self.dir,
                env=self.env,
                capture_output=True,
            ).returncode
            == 0
        )

    def decisions(self, monkeypatch: pytest.MonkeyPatch, before: str = "") -> int:
        """Run the command in the tree, as the plan step does.

        Returns:
            Its status, as the launcher ends it.

        """
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.dir)
        argv = ["--before", before, "--store", STORE, str(self.out)]
        return launcher.ended(lambda: vex_decisions.main(argv))

    def args(self) -> list[str]:
        """Read the arguments written for stele.

        Returns:
            Each NUL-terminated argument, in order.

        """
        text = self.out.read_bytes().decode()
        assert not text or text.endswith("\0"), text
        return text.split("\0")[:-1]


@pytest.fixture
def tree(tmp_path: Path, env: support.Env) -> Tree:
    """Plant a tree whose default branch holds two decisions.

    Returns:
        The tree.

    """
    planted = Tree(tmp_path, env=env)
    planted.commit(A, B, README)
    return planted


def test_a_dispatch_signs_every_tracked_decision_unsigned_only(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No before-sha: the state mode, then one --decision= per file."""
    status = tree.decisions(monkeypatch)
    out, err = capfd.readouterr()
    assert (status, out) == (0, ""), err
    assert tree.args() == [*STATE, f"--decision={A}", f"--decision={B}"]


def test_a_before_sha_that_is_no_commit_is_a_state(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new branch's zeros: no range to read, so every decision."""
    status = tree.decisions(monkeypatch, "0" * 40)
    out, err = capfd.readouterr()
    assert (status, out) == (0, ""), err
    assert tree.args() == [*STATE, f"--decision={A}", f"--decision={B}"]


def test_a_state_with_no_decisions_is_a_notice_and_no_arguments(
    tmp_path: Path,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a README under security/vex/: the notice, OUT empty, exit 0."""
    planted = Tree(tmp_path, env=env)
    planted.commit(README)
    planted.out.write_text("stale\0")
    status = planted.decisions(monkeypatch)
    out, err = capfd.readouterr()
    assert (status, out) == (0, NO_STATE), err
    assert not planted.args()


def test_a_push_of_one_decision_signs_it(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The range mode: no mode flags, the one changed decision."""
    before = tree.commit(C)
    status = tree.decisions(monkeypatch, before)
    out, err = capfd.readouterr()
    assert (status, out) == (0, ""), err
    assert tree.args() == [f"--decision={C}"]


def test_a_push_of_two_decisions_is_refused_by_name(
    tree: Tree,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one sentence lint:vex-one-per-merge prints, as an error."""
    as_task(TASK)
    before = tree.commit(A, C)
    status = tree.decisions(monkeypatch, before)
    assert (status, capfd.readouterr()) == (1, ("", REFUSED))
    assert not tree.args()


def test_a_push_that_changed_no_decision_is_a_notice(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the README moved: the range's notice, OUT empty, exit 0."""
    before = tree.commit(README)
    status = tree.decisions(monkeypatch, before)
    out, err = capfd.readouterr()
    assert (status, out) == (0, NO_RANGE), err
    assert not tree.args()


def test_a_deletion_is_not_signed(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removed: nothing to sign, so the range's notice."""
    before = tree.commit(remove=(A,))
    status = tree.decisions(monkeypatch, before)
    out, err = capfd.readouterr()
    assert (status, out) == (0, NO_RANGE), err
    assert not tree.args()


def test_a_rename_with_an_edit_is_signed_at_its_new_name(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Moved and edited: new bytes at a new name, so it is signed (#1615)."""
    before = tree.git("rev-parse", "HEAD").strip()
    tree.git("mv", A, C)
    tree.commit(C)
    status = tree.decisions(monkeypatch, before)
    out, err = capfd.readouterr()
    assert (status, out) == (0, ""), err
    assert tree.args() == [f"--decision={C}"]


def test_a_pure_rename_is_signed(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Moved alone: listed, and the store decides if its bytes are held."""
    before = tree.git("rev-parse", "HEAD").strip()
    tree.git("mv", A, C)
    tree.commit()
    status = tree.decisions(monkeypatch, before)
    out, err = capfd.readouterr()
    assert (status, out) == (0, ""), err
    assert tree.args() == [f"--decision={C}"]


def test_a_repository_git_cannot_read_is_not_a_state(
    tree: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unreadable config: refused, never "this before-sha is no commit"."""
    monkeypatch.setattr(sys, "argv", [TASK])
    before = tree.git("rev-parse", "HEAD").strip()
    with (tree.dir / ".git" / "config").open("a") as config:
        config.write("[core\n")
    assert tree.decisions(monkeypatch, before) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(
        f"{TASK}: git could not say whether '{before}' is a commit (exit 128): fatal: "
    ), err


def test_the_before_sha_and_the_store_are_required(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither given: a usage error naming both, and nothing written.

    The workflow always passes the push's before-sha, empty on a
    dispatch, and the store.
    """
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.chdir(tree.dir)
    with pytest.raises(SystemExit) as stopped:
        vex_decisions.main([str(tree.out)])
    out, err = capfd.readouterr()
    assert (stopped.value.code, out) == (support.USAGE, "")
    assert err.splitlines()[-1] == (
        "belt vex-decisions: error: the following arguments are required:"
        " --before, --store"
    )
    assert not tree.out.exists()


def test_help_names_the_command_and_its_arguments(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        vex_decisions.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out == (
        "usage: belt vex-decisions [-h] --before BEFORE --store STORE out\n"
        "\n"
        "The VEX decisions vex-attest signs this run, as stele's arguments.\n"
        "\n"
        "positional arguments:\n"
        "  out              the file stele's arguments go to\n"
        "\n"
        "options:\n"
        "  -h, --help       show this help message and exit\n"
        "  --before BEFORE  the push's before-sha\n"
        "  --store STORE    the attestation store\n"
    )


def test_the_count_and_the_signing_list_agree(
    tree: Tree,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One range, one reader (#1615): the lint reds and the push refuses."""
    as_task(TASK)
    tree.git("update-ref", "refs/remotes/origin/main", "HEAD")
    tree.git("switch", "-q", "-c", "feature")
    tree.commit(A)
    tree.commit(C)
    status = tree.decisions(monkeypatch, "origin/main")
    assert (status, capfd.readouterr()) == (1, ("", REFUSED))
    as_task(vex_one_per_merge.NAME)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    status = vex_one_per_merge.main([])
    out, err = capfd.readouterr()
    assert status == 1, out
    assert f"{vex_one_per_merge.SENTENCE}:\n  {A}\n  {C}\n" in err
