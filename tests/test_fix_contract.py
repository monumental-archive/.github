"""Table tests for the fixer contract on fix:python and fix:markdown (#2496).

A fixer writes what the machine can and exits 0; it exits non-zero only
when it could not run. What remains is its lint's to report. Each row
runs the task's own file, as mise does, in a planted repository: a
finding the tool cannot fix beside one it can, then a config the tool
refuses.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

GIT = support.tool("git")
BELT = support.MISE
# S307, which ruff reports and never rewrites, beside a line past the
# length that ruff format rewraps.
PYTHON = (
    '"""A module."""\n'
    "\n"
    'value = eval("1")\n'
    'names = {"alpha": 1111111111, "beta": 2222222222, "gamma": 3333333333,'
    ' "delta": 4444444444}\n'
)
LONG = PYTHON.splitlines()[3]
# MD033, raw HTML, which rumdl reports and never rewrites, beside MD009,
# trailing spaces, which it removes.
MARKDOWN = "# Title\n\n<div>raw</div>\n\nA line with trailing spaces.   \n"


class Planted:
    """A planted, tracked repository and the fixers' task files run in it."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: support.TaskRunner
    ) -> None:
        """Make an empty git repository and the task's environment."""
        self.task_run = task_run
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.env = env(ORG_BELT_DIR=str(BELT), ORG_PYTHON=sys.executable)
        subprocess.run([GIT, "init", "-q"], cwd=self.tree, env=self.env, check=True)

    def plant(self, name: str, text: str) -> None:
        """Write and track one file."""
        (self.tree / name).write_text(text, encoding="utf-8")
        subprocess.run([GIT, "add", name], cwd=self.tree, env=self.env, check=True)

    def read(self, name: str) -> str:
        """Read one planted file.

        Returns:
            Its text.

        """
        return (self.tree / name).read_text(encoding="utf-8")

    def run(self, task: str) -> subprocess.CompletedProcess[str]:
        """Run a task's file in the planted repository.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )


@fixture
def planted(tmp_path: Path, env: support.Env, task_run: support.TaskRunner) -> Planted:
    """Give each row its own planted repository.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, task_run=task_run)


def test_python_formats_past_a_finding_ruff_cannot_fix(planted: Planted) -> None:
    """The finding is left at 0, and the long line is still rewrapped."""
    planted.plant("a.py", PYTHON)
    done = planted.run("fix:python")
    assert done.returncode == 0, done.stdout + done.stderr
    after = planted.read("a.py")
    assert 'value = eval("1")\n' in after
    assert LONG not in after
    assert '    "alpha": 1111111111,\n' in after


def test_markdown_fixes_past_a_finding_rumdl_cannot_fix(planted: Planted) -> None:
    """The raw HTML is left at 0, and the trailing spaces are removed."""
    planted.plant("a.md", MARKDOWN)
    done = planted.run("fix:markdown")
    assert done.returncode == 0, done.stdout + done.stderr
    assert planted.read("a.md") == MARKDOWN.replace("spaces.   \n", "spaces.\n")


def test_markdown_under_a_config_rumdl_refuses_is_red(
    planted: Planted, tmp_path: Path
) -> None:
    """No config where the belt names one: rumdl could not run, non-zero."""
    planted.plant("a.md", MARKDOWN)
    empty = tmp_path / "belt"
    empty.mkdir()
    planted.env["ORG_BELT_DIR"] = str(empty)
    done = planted.run("fix:markdown")
    assert done.returncode != 0, done.stdout
    assert planted.read("a.md") == MARKDOWN


@pytest.mark.parametrize("task", ["fix:python", "fix:markdown"])
def test_nothing_tracked_is_a_skip(task: str, planted: Planted) -> None:
    """No file of the kind: the skip, at 0."""
    done = planted.run(task)
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith("tracked, skipped\n"), done.stdout
