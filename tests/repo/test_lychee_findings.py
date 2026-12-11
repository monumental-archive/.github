"""audit:links' own file under the belt's pinned lychee (#1955, #2706).

Each row runs the task's file in a planted, tracked tree whose one
link is relative, so lychee needs no network: a broken link is the
quoted record and lychee's 2, a sound one no record and 0. Run against
`origin/main`'s config before #1955, the record row fails: that body ran
lychee in its human mode and recorded nothing. The command's own rows
are tests/unit/test_lychee_findings.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.lychee_findings import NOT_FOUND, TASK, records

if TYPE_CHECKING:
    from pathlib import Path

HERE = repo_support.MISE


class Task:
    """audit:links' body under the belt's pinned lychee, offline by planting."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: repo_support.TaskRunner
    ) -> None:
        """Plant a tracked tree with one markdown file linking `other.md`."""
        self.task_run = task_run
        self.make_env = env
        if support.optional_tool("lychee") is None:
            pytest.skip("the belt's lychee is not on PATH")
        self.tmp = tmp_path
        self.root = self.tmp / "tree"
        self.root.mkdir()
        self.file = self.tmp / "findings" / "job.jsonl"
        (self.root / "a.md").write_text("# a\n\nsee [o](other.md)\n")
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "init", "-q"], env=self.make_env(), check=True)

    def run_task(self) -> subprocess.CompletedProcess[str]:
        """Track the tree and run audit:links in it.

        Returns:
            The finished process.

        """
        git = ["git", "-C", str(self.root)]
        subprocess.run([*git, "add", "-A"], env=self.make_env(), check=True)
        run = self.task_run(TASK)
        return subprocess.run(
            run.argv,
            capture_output=True,
            text=True,
            env=self.make_env(
                **run.env,
                ORG_BELT_DIR=str(HERE),
                ORG_PYTHON=sys.executable,
                ORG_FINDINGS=str(self.file),
            ),
            cwd=self.root,
        )


@pytest.fixture
def task(tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner) -> Task:
    """Give each row its own Task.

    Returns:
        The row's Task.

    """
    return Task(tmp_path, env=env, task_run=task_run)


def test_a_broken_link_is_the_record_and_lychee_s_red(task: Task) -> None:
    """`other.md` missing: one record read back, lychee's 2."""
    done = task.run_task()
    assert done.returncode == 2, done.stderr
    url = (task.root / "other.md").as_uri()
    assert records(task.file) == [
        {
            "v": 1,
            "task": TASK,
            "subject": "a.md",
            "message": f"{url}: {NOT_FOUND}",
            "detail": ["line 3"],
        }
    ]


def test_a_sound_link_is_no_record_and_lychee_s_green(task: Task) -> None:
    """`other.md` present: no record, lychee's 0."""
    (task.root / "other.md").write_text("# other\n")
    done = task.run_task()
    assert done.returncode == 0, done.stderr
    assert records(task.file) == []
    assert done.stdout == f"{TASK}: lychee: 0 broken link(s)\n"
