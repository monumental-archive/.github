"""Table tests for belt/own_audits.py, `belt own-audits` (#704, #3305).

The platforms its rows run on are test_audit_legs.py's, beside the fuzz
search's (#3910).

A row per branch, each asserting its message: a config that does not decode,
no task of the repository's own, an own task that is hidden, own tasks
printed as the matrix a workflow reads, and a stray argument. The belt whose
audit tasks are left out is the real one, the package's own tree.

The tasks are the tracked files' (#3550). The mise first on PATH fails
whatever it is asked, so a row that reaches it is red.
"""

import os
from typing import TYPE_CHECKING

import pytest

from belt import gate_table, launcher, own_audits

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins
    from tests.support.workflow_command import Runner

# The workflow step runs the command outside mise, so its findings carry
# the command's own name (findings.task_name).
TASK = "own-audits"
NONE = ["any=false", "tasks=[]"]


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the step does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task", "runner")


class Planted:
    """A repository of tracked files; the command's verdict."""

    def __init__(self, tree: Path, track: support.Track) -> None:
        """Keep where the files go."""
        self.tree = tree
        self.track = track

    def files(self, files: dict[str, str]) -> None:
        """Write and track them."""
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        self.track(self.tree)


def run(
    capfd: pytest.CaptureFixture[str], runner: Runner, argv: tuple[str, ...] = ()
) -> tuple[int, list[str], list[str]]:
    """Call the command's main in this process, ended as the launcher ends it.

    Returns:
        Its status, then its stdout and stderr lines.

    """
    status = launcher.ended(lambda: own_audits.main(list(argv)))
    out, err = runner.outputs(), capfd.readouterr().err
    return status, out.splitlines(), err.splitlines()


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    track: support.Track,
) -> Planted:
    """Give each row its own Planted, and stand in its tree.

    Returns:
        The row's Planted.

    """
    tree = tmp_path / "tree"
    tree.mkdir()
    store.plant(tmp_path / "bin" / "mise", "#!/bin/sh\nexit 9\n")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.chdir(tree)
    return Planted(tree, track)


def table(*names: str, more: str = "") -> str:
    """Write a config that defines tasks.

    Returns:
        Its text, `more` in each task's table.

    """
    return "".join(f'[tasks."{name}"]\nrun = "true"\n{more}' for name in names)


def test_a_config_that_does_not_decode_is_refused_never_an_empty_matrix(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """By its file, and no output line."""
    planted.files({"mise.toml": "tasks = 1\n"})
    assert run(capfd, runner) == (
        1,
        [],
        ["own-audits: mise.toml: tasks is not a table"],
    )


def test_none_prints_any_false_and_an_empty_matrix(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Tasks of other names, and a belt task given an environment: no job."""
    config = '[tasks."audit:mutants"]\nmise_env = "rust"\n'
    planted.files({"mise.toml": table("lint:x", "audit", "my-audit:x") + config})
    assert run(capfd, runner) == (0, NONE, [])


def test_an_untracked_config_defines_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """What git does not track is no part of the repository."""
    planted.files({"README.md": ""})
    (planted.tree / "mise.toml").write_text(table("audit:custom"))
    assert run(capfd, runner) == (0, NONE, [])


def test_a_hidden_own_task_is_not_listed(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """In a table and in a file's header, as `mise tasks ls` hides it."""
    file = "#!/usr/bin/env bash\n#MISE hide=true\nset -euo pipefail\n"
    files = {
        "mise.toml": table("audit:hidden", more="hide = true\n"),
        "mise-tasks/audit/other": file,
    }
    planted.files(files)
    assert run(capfd, runner) == (0, NONE, [])


def test_two_own_tasks_print_any_true_and_both_as_the_matrix(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """A table and a file, one a name of two colons, sorted, on the one platform."""
    image = gate_table.images()["linux-x64"]
    rows = ",".join(
        f'{{"task":"{task}","name":"{task}","image":"{image}"}}'
        for task in ("audit:custom", "audit:web:links")
    )
    planted.files({
        "mise.toml": table("audit:web:links"),
        "mise-tasks/audit/custom": "#!/usr/bin/env bash\n",
    })
    assert run(capfd, runner) == (
        0,
        ["any=true", f"tasks=[{rows}]"],
        [],
    )


def test_a_stray_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """An argument: argparse refuses, exit 2."""
    planted.files({"mise.toml": table("audit:custom")})
    with pytest.raises(SystemExit) as ended:
        run(capfd, runner, ("audit:custom",))
    out, err = runner.outputs(), capfd.readouterr().err
    assert (ended.value.code, out) == (2, "")
    assert (
        err.splitlines()[-1]
        == "belt own-audits: error: unrecognized arguments: audit:custom"
    )
