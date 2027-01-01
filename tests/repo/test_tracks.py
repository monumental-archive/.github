"""The task files of fix:tracks and lint:tracks start `belt tracks` (#2191).

Each runs its file as mise runs it, in an empty git tree, which is not
the canon: each half's skip is the command's own. The command's rows are
tests/unit/test_tracks.py's.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support


@pytest.mark.parametrize("task", ["lint:tracks", "fix:tracks"])
def test_the_task_files_start_the_belt(
    task: str,
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
) -> None:
    """Each half's file runs the command: an empty tree is its skip."""
    planted = env()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=planted, check=True)
    as_mise = task_run(task)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=planted | as_mise.env,
        capture_output=True,
        text=True,
    )
    want = f"{task}: no tracked security/identity.toml, not the canon, skipped\n"
    assert (done.returncode, done.stdout, done.stderr) == (0, want, "")
