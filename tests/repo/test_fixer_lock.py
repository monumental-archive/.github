"""A fixer waits only on its own tree (#3342).

mise shares a lock's name across the machine, so the belt's `fix:*`
files name their tree in it. The row plants the belt's own `#MISE` lock
line in two task files of each scratch tree, and
runs them under a real mise. mise's word that a task waits is the
evidence, never a time: the first task holds the lock until the row
has read what the second one said.
"""

import subprocess
from typing import TYPE_CHECKING, Protocol

import pytest

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

# Holds its lock until the row writes the file its argument names.
HOLD = 'echo held\nuntil [[ -e "$1" ]]; do sleep 0.1; done\n'
NEXT = "echo ran\n"
WAITS = "[next] waiting for lock "


class Waits(Protocol):
    """The `waits` fixture: whether one tree's task waits on another's."""

    def __call__(self, held: str, asked: str) -> bool:
        """Hold the lock in tree `held`, then run a task in tree `asked`."""
        ...


@pytest.fixture
def waits(tmp_path: Path, env: support.Env, store: standins.Store) -> Waits:
    """Give the row two trees whose tasks take the belt's lock line.

    Returns:
        The runner.

    """
    fixers = (repo_support.MISE / "tasks" / "fix").iterdir()
    # One line for every fixer: two would be two locks on one tree.
    (lock,) = {
        line
        for fixer in fixers
        for line in fixer.read_text().splitlines()
        if line.startswith("#MISE lock=")
    }
    opening = f"#!/usr/bin/env bash\n{lock}\nset -euo pipefail\n"
    for name in ("one", "two"):
        tasks = tmp_path / name / "mise-tasks"
        store.plant(tasks / "hold", opening + HOLD)
        store.plant(tasks / "next", opening + NEXT)
    environ = repo_support.mise_env(tmp_path, env=env)

    def started(tree: str, *task: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["mise", "run", *task],
            cwd=tmp_path / tree,
            env=environ,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def said(run: subprocess.Popen[str], *starts: str) -> str:
        """Read a run's output up to the first line that starts as asked.

        Returns:
            That line.

        """
        assert run.stdout is not None
        read: list[str] = []
        for line in run.stdout:
            if line.startswith(starts):
                return line
            read.append(line)
        pytest.fail(f"no line starts {starts}:\n{''.join(read)}")

    def run(held: str, asked: str) -> bool:
        release = tmp_path / f"release-{held}-{asked}"
        with started(held, "hold", str(release)) as holder:
            said(holder, "held")
            with started(asked, "next") as other:
                try:
                    line = said(other, WAITS, "ran")
                finally:
                    release.touch()
                rest, _ = other.communicate(timeout=60)
            holder.communicate(timeout=60)
        assert (holder.returncode, other.returncode) == (0, 0), rest
        return line.startswith(WAITS)

    return run


def test_two_trees_fix_at_once_and_one_tree_takes_turns(waits: Waits) -> None:
    """Another tree's fixer runs beside this one's; this tree's own waits."""
    assert not waits("one", "two")
    assert waits("one", "one")
