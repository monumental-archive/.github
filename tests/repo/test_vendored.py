"""lint:vendored's own file, run as mise runs it (#1160).

Each row plants a real git tree and runs the task's file, which starts
the belt, and asserts its status and every line it prints. The
command's rows, in process, are tests/unit/test_vendored.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import vendored
from tests.support.vendored import MANIFEST, TASK, Tree, red, skill_tree

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support

TASK_ROWS = [
    pytest.param(
        (skill_tree(), 0, [f"{TASK}: 2 files verified against 1 manifests"], []),
        id="pass",
    ),
    pytest.param(
        (
            skill_tree({"vendor/atlas/SKILL.md": b"# edited\n"}),
            vendored.EXIT_RED,
            [],
            red(
                f"vendor/atlas/SKILL.md does not match its sha256 in {MANIFEST} "
                "(edited in place, or re-fetched without updating the manifest)"
            ),
        ),
        id="red",
    ),
]


@pytest.mark.parametrize("row", TASK_ROWS)
def test_the_task_file_runs_the_lint(
    tmp_path: Path,
    track: support.Track,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    row: tuple[dict[str, bytes | str], int, list[str], list[str]],
) -> None:
    """lint:vendored's own file starts the belt and keeps its status."""
    files, status, out, err = row
    Tree(tmp_path, track).plant(files)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env(ORG_PYTHON=sys.executable, ORG_FINDINGS="") | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == status, done.stderr
    assert (done.stdout.splitlines(), done.stderr.splitlines()) == (out, err)
