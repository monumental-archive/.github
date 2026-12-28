"""lint:scaffold-assembly's task file, over the canon's own scaffold/ (#777).

The one row runs the task's file as mise runs it, on links to the
canon's scaffold/ and LICENSE, with a stand-in mise
first on PATH. It holds that the file starts the command, and that every
stub the command declines is one the canon tracks. What the command does
is tests/unit/test_scaffold_assembly.py's (#2803). The assembled
repository's own gate is the real task's business in the canon's gate,
not this row's.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import canon_files, scaffold_assembly, selections
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

TASK = "lint:scaffold-assembly"


@pytest.fixture
def scaffold(tmp_path: Path, plant: repo_support.Plant, track: support.Track) -> Path:
    """Plant the canon's own scaffold and what it is assembled with, tracked.

    Returns:
        The tree's top.

    """
    stubs = repo_support.tracked(repo_support.CANON, "scaffold/")
    beside = repo_support.tracked(
        repo_support.CANON, "LICENSE", "mise.lock", selections.LOCK_TREES
    )
    tree = plant(tmp_path / "canon", [*stubs, *beside], {})
    track(tree)
    return tree


def test_the_task_assembles_the_canons_own_scaffold(
    scaffold: Path,
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> None:
    """The file runs the command: every stub but the declined, all green."""
    listing = support.listing("fix:one", "lint:one")
    bin_dir = support.mise_stub(store, tmp_path / "bin", listing)
    as_mise = task_run(TASK)
    environ = env(ORG_FINDINGS="")
    environ["PATH"] = f"{bin_dir}:{environ['PATH']}"
    done = subprocess.run(
        as_mise.argv,
        cwd=scaffold,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr) == (0, "")
    said = done.stdout.splitlines()
    stubs = repo_support.tracked(repo_support.CANON, "scaffold/")
    # The security statement's master is the one more.
    left = len(scaffold_assembly.DECLINED) + len(canon_files.RENDERED) + 1
    count = len(stubs) - left
    assert (said[0], said[-1]) == (
        f"{TASK}: {count} stub(s) assembled into a scratch repository",
        f"{TASK}: 1 fixer(s) then 1 gate task(s), all green",
    )
    assert (bin_dir / "ran").read_text() == "fix:canon-files\nfix:one\nlint:one\n"
