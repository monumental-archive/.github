"""lint:toolbelt-lock's own file, run as mise runs it (#2706).

The task file is one launch line, `belt toolbelt-lock`: each row plants
a git tree, runs the file in it under bash with the belt's environment,
and asserts its lines and status, a pass and a red. The command's own
rows, in process, are tests/unit/test_toolbelt_lock.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from tests.support.toolbelt_lock import CONFIG, LOCK, TASK

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support

TASK_ROWS = [
    pytest.param(
        (
            {"mise.toml": CONFIG, "mise.lock": LOCK},
            0,
            [f"{TASK}: 2 tools locked in mise.lock"],
            [],
        ),
        id="pass",
    ),
    pytest.param(
        (
            {"mise.toml": '[tools]\nzig = "0.15.1"\n', "mise.lock": LOCK},
            1,
            [],
            [f"{TASK}: mise.toml pins tools absent from mise.lock: zig"],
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
    row: tuple[dict[str, str], int, list[str], list[str]],
) -> None:
    """lint:toolbelt-lock's own file starts the belt and keeps its status."""
    files, status, out, err = row
    for rel, body in files.items():
        (tmp_path / rel).write_text(body)
    track(tmp_path)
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
