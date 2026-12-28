"""The task files of fix:tracks and lint:tracks start `belt tracks` (#2191).

Each runs its file as mise runs it, in an empty git tree: each half's
skip is the command's own. The command's rows are
tests/unit/test_tracks.py's.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support


@pytest.mark.parametrize(
    ("task", "want"),
    [
        pytest.param(
            "lint:tracks",
            "lint:tracks: no tracked security/identity.toml, not the canon, skipped",
            id="lint off the canon",
        ),
        pytest.param(
            "fix:tracks", "fix:tracks: no track data, skipped", id="fix with no data"
        ),
    ],
)
def test_the_task_files_start_the_belt(
    task: str,
    want: str,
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
    assert (done.returncode, done.stdout, done.stderr) == (0, f"{want}\n", "")
