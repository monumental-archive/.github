"""lint:toolbelt-lock's own file, run as mise runs it (#2706).

The task file is one launch line, `belt toolbelt-lock`: each row plants
a git tree, runs the file in it under bash with the belt's environment,
and asserts its lines and status, a pass and a red. One row runs it on
the canon's own tree, and one reads that its header declares no cache.
The command's own rows, in process, are tests/unit/test_toolbelt_lock.py's.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import mise_config
from tests.repo import support as repo_support
from tests.support.toolbelt_lock import CONFIG, LOCK, TASK, mise_env

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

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
            [
                f"{TASK}: `mise lock --check` refuses the locks",
                "    - zig@0.15.1 is not in the lockfile",
                "  hint: run `mise lock` to update the lockfile",
            ],
        ),
        id="red",
    ),
]


@pytest.fixture
def lint(
    env: support.Env,
    task_run: repo_support.TaskRunner,
    tmp_path_factory: pytest.TempPathFactory,
) -> Callable[[Path], subprocess.CompletedProcess[str]]:
    """Run the task's file in a tree, its mise knowing nothing of this machine.

    Returns:
        The runner: a tree to the finished process, its output captured.

    """
    as_mise = task_run(TASK)
    home = mise_env(tmp_path_factory.mktemp("home"))

    def run(tree: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=env(ORG_FINDINGS="") | home | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize("row", TASK_ROWS)
def test_the_task_file_runs_the_lint(
    tmp_path: Path,
    track: support.Track,
    lint: Callable[[Path], subprocess.CompletedProcess[str]],
    row: tuple[dict[str, str], int, list[str], list[str]],
) -> None:
    """lint:toolbelt-lock's own file starts the belt and keeps its status."""
    files, status, out, err = row
    for rel, body in files.items():
        (tmp_path / rel).write_text(body)
    track(tmp_path)
    done = lint(tmp_path)
    assert done.returncode == status, done.stderr
    # mise's own lines name the directory and the version of mise.
    said = [line for line in done.stderr.splitlines() if "mise ERROR" not in line]
    assert (done.stdout.splitlines(), said) == (out, err)


def test_the_canons_own_locks_pass(
    lint: Callable[[Path], subprocess.CompletedProcess[str]],
) -> None:
    """Every environment of this tree: a line for each lock, and no finding."""
    done = lint(repo_support.CANON)
    assert (done.returncode, done.stderr) == (0, "")
    configs = mise_config.tree_configs(repo_support.CANON)
    named = [line.rsplit(" ", 1)[1] for line in done.stdout.splitlines()]
    assert named == [mise_config.lock_of(config) for config in configs]


def test_the_lint_is_not_cached() -> None:
    """It starts mise, which reads more than a header can declare (#3462)."""
    assert mise_config.header(repo_support.task_file(TASK)).keys() == {
        "description",
        "dir",
    }
