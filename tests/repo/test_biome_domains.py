"""lint:biome-domains' task file, run as mise runs it (#2191, #2706).

The task's file is one command: the launch line, the command's name
and the three files it judges. Its one row runs the file on a tracked
tree with a stub `biome` first on PATH and asserts the pass line. The
command's decisions, its skip among them, are
tests/unit/test_biome_domains.py's.
"""

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from tests.repo import support as repo_support
from tests.support.biome_domains import TASK, VERSION, Planted

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


def test_the_task_starts_the_belt_on_the_three_files(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> None:
    """A tracked domain table: the task's file runs the command on the tree."""
    stubs = tmp_path / "stubs"
    planted = Planted(tmp_path / "tree", stubs, store)
    track(planted.root)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        env=env(
            ORG_CANON_DIR=str(repo_support.CANON),
            ORG_PYTHON=sys.executable,
            PATH=f"{stubs}{os.pathsep}{env().get('PATH', '')}",
        )
        | as_mise.env,
        cwd=planted.root,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.splitlines() == [
        f"{TASK}: 2 domains and 2 nursery rules agree with biome {VERSION}"
    ]
