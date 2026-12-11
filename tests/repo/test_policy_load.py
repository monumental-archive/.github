"""lint:policy-load's own file, run as mise runs it (#617, #2189).

The command's rows are tests/unit/test_policy_load.py's. This row runs
the task's one belt start in a planted tree, one tracked document
loaded by a stub stele first on PATH, end to end.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

from tests.repo import support as repo_support
from tests.unit.test_policy_load import ASSERT, TASK, Planted

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_the_task_loads_through_the_belt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, task_run: repo_support.TaskRunner
) -> None:
    """One tracked document: the task's one belt start loads it."""
    planted = Planted(tmp_path, monkeypatch)
    planted.plant(ASSERT)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=planted.tree,
        env=planted.env
        | as_mise.env
        | {"ORG_CANON_DIR": str(repo_support.CANON), "ORG_PYTHON": sys.executable},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0
    assert done.stdout.splitlines() == [
        f"{TASK}: 1 policy document(s) load against the pinned stele"
    ]
    assert planted.logged() == [f"verify policy --assert-policy {ASSERT}"]
