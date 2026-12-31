"""The canon's `test` task file run under the decoy (#1463).

The rows run the `test` task's own file over a planted tree: the belt,
a passing unit test and a repository one that runs `git add` with
whatever environment it was given. The file runs with `GIT_DIR` at a
throwaway repository, the environment git hands a pre-push hook in a
linked worktree (#857). The throwaway stands in for the real
repository: its index must come out byte-identical, and the leak must
be red by name. The helper's own rows are tests/unit/test_git_decoy.py's.

Every git call in this file passes a scrubbed `env=`: the rows run under
the very hook they are about.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import git_decoy as gd
from tests.repo import support as repo_support
from tests.support.git_decoy import snapshot, throwaway

if TYPE_CHECKING:
    from tests.support import shared as support

PASSING = """\
def test_ok():
    pass
"""

# The planted fault: `git add` in a fresh directory, with the environment
# the test was handed. `env=` is the one thing a careful harness adds.
LEAKY = """\
import os
import pathlib
import subprocess

ENV = {ENV}


def test_stage_a_fixture(tmp_path):
    if ENV is not None:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=ENV, check=True)
    pathlib.Path(tmp_path, "leak.txt").write_text("x\\n")
    subprocess.run(["git", "add", "leak.txt"], cwd=tmp_path, env=ENV, check=True)
"""


# The careful harness's environment, planted as code into a module that
# cannot import tests/support: what git needs and nothing of git's own.
SCRUB = '{"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}'


class Task:
    """The `test` task's body, run over a planted tree."""

    def __init__(
        self, tmp_path: Path, *, belt: repo_support.Belt, env: support.Env
    ) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.plant_belt = belt
        self.make_env = env
        self.tmp = tmp_path

    def plant(self, *, scrubbed: bool) -> tuple[Path, Path]:
        """Build a tree holding one test per root and the git-running one.

        Returns:
            The tree, and the throwaway repository GIT_DIR names.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        base = Path(tmp)
        tree = base / "tree"
        # The runner and all it reads, as the tree's own: the whole belt,
        # and in the two roots the body names, a planted test each.
        self.plant_belt(tree)
        for root in ("unit", "repo"):
            (tree / "tests" / root).mkdir(parents=True)
        (tree / "tests" / "unit" / "test_ok.py").write_text(PASSING)
        leaky = LEAKY.replace("{ENV}", SCRUB if scrubbed else "None")
        (tree / "tests" / "repo" / "test_leaky.py").write_text(leaky)
        return tree, throwaway(base / "real", env=self.make_env)


@pytest.fixture
def task(tmp_path: Path, belt: repo_support.Belt, env: support.Env) -> Task:
    """Give each row its own Task.

    Returns:
        The row's Task.

    """
    return Task(tmp_path, belt=belt, env=env)


def run_body(
    tree: Path, real: Path, *, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Run the test task's file as a pre-push hook in a linked worktree would.

    Returns:
        The finished process.

    """
    return subprocess.run(
        ["bash", str(repo_support.CANON / "mise-tasks" / "test")],
        cwd=tree,
        env={**env(), "GIT_DIR": str(real / ".git")},
        capture_output=True,
        text=True,
    )


def test_a_leaking_test_is_red_and_never_reaches_the_repository(
    task: Task, env: support.Env
) -> None:
    """A bare `git add` reds the task by path, and the real index holds.

    The row that fails before #1463: the body exited 0 and the
    throwaway repository's index gained `leak.txt`.
    """
    tree, real = task.plant(scrubbed=False)
    before = snapshot(real, env=env)
    r = run_body(tree, real, env=env)
    assert snapshot(real, env=env) == before, "the leak reached the repository"
    assert r.returncode == 1, r.stderr
    assert gd.MESSAGE in r.stderr
    assert "staged: A\tleak.txt" in r.stderr


def test_a_scrubbed_test_is_green(task: Task, env: support.Env) -> None:
    """The same tree, with the scrub its neighbours carry, passes."""
    tree, real = task.plant(scrubbed=True)
    before = snapshot(real, env=env)
    r = run_body(tree, real, env=env)
    assert r.returncode == 0, r.stderr
    assert gd.MESSAGE not in r.stderr
    assert snapshot(real, env=env) == before
