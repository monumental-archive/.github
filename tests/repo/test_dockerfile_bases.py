"""lint:from-digests' own file starts the belt and keeps its status (#715).

Each row plants a tracked tree holding one Dockerfile and runs the
task's file as mise runs it: a pinned base passes, an unpinned one is
red with its finding. The command's own rows are
tests/unit/test_dockerfile_bases.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import from_digests
from tests.support.dockerfile_bases import HINT, PINNED, TASK

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support


@pytest.mark.parametrize(
    "row",
    [
        pytest.param((f"FROM {PINNED}\n", 0, [f"{TASK}: ok"], []), id="pass"),
        pytest.param(
            (
                "FROM rust:1\n",
                from_digests.EXIT_RED,
                [],
                [f"{TASK}: FROM without a digest pin: Dockerfile(rust:1)", HINT],
            ),
            id="red",
        ),
    ],
)
def test_the_task_file_runs_the_lint(
    tmp_path: Path,
    track: support.Track,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    row: tuple[str, int, list[str], list[str]],
) -> None:
    """lint:from-digests' own file starts the belt and keeps its status."""
    text, status, out, err = row
    (tmp_path / "Dockerfile").write_text(text)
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
