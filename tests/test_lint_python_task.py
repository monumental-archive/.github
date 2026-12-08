"""lint:python runs both of its checks and returns red once (#2500).

The task holds two checks, `ruff check` and `ruff format --check`, and
neither needs the other's result. A red from the first once ended the
task before the second ran, so a file with a lint finding and a
formatting difference showed its second finding only after the first
was mended.

The row runs the task's own file with the pinned ruff and the
delivered config, in a planted git tree tracking one file that holds
both findings, and asserts both of the task's messages.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from tests import support

pytestmark = pytest.mark.belt_child

if TYPE_CHECKING:
    from pathlib import Path


# An unused import for `ruff check`, and `x=1` for the formatter.
PLANTED = '"""A planted module."""\n\nimport os\n\nx=1\n'

CHECK = (
    "lint:python: findings above — run fix:python for ruff's safe fixes;"
    " the rest by hand\n"
)
FORMAT = "lint:python: formatting differs from the org's — run fix:python\n"


# Both checks report, and the task is red once (#2500).
def test_a_check_finding_does_not_hide_a_format_finding(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> None:
    """A file red under both checks gets both messages and exit 1."""
    environ = env(ORG_BELT_DIR=str(support.MISE))
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=environ, check=True)
    (tmp_path / "planted.py").write_text(PLANTED)
    subprocess.run(["git", "add", "planted.py"], cwd=tmp_path, env=environ, check=True)
    as_mise = task_run("lint:python")
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    assert "unused-import" in done.stdout
    assert "1 file would be reformatted" in done.stdout
    assert done.stderr == CHECK + FORMAT
