"""audit:spec-drift's task file starts `belt spec-drift` (#349 S2).

On a canon tree with no pinned matrix, the task's file runs as mise
runs it and the command reds on the missing input, before any fetch.
The command's rows are tests/unit/test_spec_drift.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support

TASK = "audit:spec-drift"


def test_the_task_runs_the_command(
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    track: support.Track,
) -> None:
    """On a canon tree the task's file starts the command, before any fetch."""
    (tmp_path / "security").mkdir()
    (tmp_path / "security/identity.toml").write_text("x = 1\n")
    track(tmp_path)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env(ORG_PYTHON=sys.executable, ORG_FINDINGS="") | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr.splitlines()[0]) == (
        1,
        (
            f"{TASK}: on the canon, and input(s) this leg reads are missing:"
            " slsa/spec-source-matrix.txt slsa/requirements.toml"
        ),
    ), done.stderr
