"""fix:canon-files' renderings under the gate's own linters (#3442).

One row plants a new repository from the scaffold's own
`.github/canon.toml`, with a table for every other master added, writes
it with the task's file, and runs the gate's tasks that read what was
written: yamllint at the delivered config, arbitre, the line caps and
the lint itself. What each rendering holds is
tests/unit/test_canon_files.py's.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

VALUES = ".github/canon.toml"
# The inputs a workflow requires, for the two that do.
REQUIRED = {
    "level.yml": 'tracks = "source"\n',
    "publish.yml": 'classes = "rust-crate"\n',
}


def test_every_master_renders_to_a_workflow_the_gate_passes(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
) -> None:
    """Every master, from the scaffold's values: written, then clean."""
    values = (repo_support.CANON / "scaffold" / VALUES).read_text()
    masters = repo_support.tracked(repo_support.CANON, "workflow-templates/*.yml")
    names = [name.removeprefix("workflow-templates/") for name in masters]
    tables = [
        f'\n[workflows."{name}"]\n{REQUIRED.get(name, "")}'
        for name in names
        if f'"{name}"' not in values
    ]
    (tmp_path / ".github").mkdir()
    (tmp_path / VALUES).write_text(values + "".join(tables))
    # lint:yaml is refused in a tree without the file yamllint is pinned in.
    (tmp_path / "mise.pypi.toml").touch()
    track(tmp_path)
    environ = env(ORG_FINDINGS="")

    def ran(task: str) -> tuple[int, str]:
        as_mise = task_run(task)
        done = subprocess.run(
            as_mise.argv,
            cwd=tmp_path,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stderr

    assert ran("fix:canon-files") == (0, "")
    track(tmp_path)
    written = repo_support.tracked(tmp_path, ".github/workflows/*.yml")
    assert written == [f".github/workflows/{name}" for name in names]
    for task in ("lint:canon-files", "lint:yaml", "lint:actions", "lint:editorconfig"):
        assert ran(task) == (0, ""), task
