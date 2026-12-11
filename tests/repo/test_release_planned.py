"""lint:release-planned's own file, run as mise runs it (#1472, #2189).

The judgment's rows are tests/unit/test_release_planned.py's. This row
runs the task's one belt start in a real git history, a release on the
commit it was planned at, end to end.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

NAME = "lint:release-planned"


def test_the_task_judges_a_release_through_the_belt(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> None:
    """The task file's one belt start reaches the helper."""
    environ = env(ORG_BELT_DIR=str(repo_support.MISE), ORG_PYTHON=sys.executable)

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            env=environ,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "--no-verify", "-m", "fix: the plan")
    planned = git("rev-parse", "HEAD")
    git(
        "commit",
        "-q",
        "--allow-empty",
        "--no-verify",
        "-m",
        f"chore: release v1.0.0 (#9)\n\nPlanned-At: {planned}\n",
    )
    as_mise = task_run(NAME)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        f"{NAME}: the release lands on {planned}, where it was planned\n",
        "",
    )
