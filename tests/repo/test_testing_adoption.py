"""`lint:test-adoption` over the canon (#1910).

The task's own file runs, as mise runs it, over the canon's own tracked
tree: the wiring. The command's rows are
tests/unit/test_testing_adoption.py's.
"""

import subprocess
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


def test_the_canon_tree_is_green(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> None:
    """The canon's own tracked tree passes."""
    as_mise = task_run("lint:test-adoption")
    done = subprocess.run(
        as_mise.argv,
        cwd=repo_support.CANON,
        env=env(tmp_path / "home", ORG_BELT_DIR=str(repo_support.MISE)) | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "lint:test-adoption: ok (Python adopted)\n"
