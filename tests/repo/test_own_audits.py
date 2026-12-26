"""The `audit` task's file starts belt/own_audits.py (#704, #2706).

A repository row: the task's own file, run as mise runs it, with a
stand-in mise first on PATH (support.mise_stub) listing the belt's
audit tasks and one of the repository's own. The command's branches
are tests/unit/test_own_audits.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins


def test_the_task_runs_the_command(
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> None:
    """The task's file starts the command: own tasks run, green."""
    bin_dir = tmp_path / "bin"
    support.mise_stub(store, bin_dir, support.listing("audit:fuzz", "audit:custom"))
    as_mise = task_run("audit")
    environ = env(
        ORG_BELT_DIR=str(repo_support.MISE),
        ORG_PYTHON=sys.executable,
        ORG_FINDINGS="",
    )
    environ["PATH"] = f"{bin_dir}:{environ['PATH']}"
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "audit: running audit:custom",
        "audit: 1 repo-defined audit task(s), all green",
    ]
    assert (bin_dir / "ran").read_text().splitlines() == ["audit:custom"]
