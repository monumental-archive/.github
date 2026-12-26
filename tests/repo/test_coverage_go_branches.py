"""The coverage tasks' files beside a go-branches line, run as mise runs them.

`coverage:check` and `coverage:adopt` run their own files (#2189) by
bash in a planted Go tree (tests/unit/test_coverage_go_branches.py's
`planted`, its stubs and its floors), and they start the real belt
commands and the real `coverage_floor.py`. Only `go` and `gobco` are
stubs, and no row runs gobco or a Go suite. `audit:coverage-go-branches`
is one command (#2706): its decisions are the unit rows'.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import subprocess
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol, Unpack

import pytest

from belt import coverage_floor as cf
from tests.support.coverage_go_branches import (
    BRANCH,
    EMPTY,
    MAIN,
    STARTED,
    Plant,
    planted,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support
    from tests.support import standins


def measuring_step(task: str) -> str:
    """Name the task that measures, of a coverage task (#1667).

    `coverage:adopt` is a sequence of task references: create the
    floor, `test`, then `coverage:adopt:write`, the measurement, which
    is the step these rows run (#2189).

    Returns:
        The task's name, or its sequence's last step.

    """
    return "coverage:adopt:write" if task == "coverage:adopt" else task


class Ran(Protocol):
    """The `ran` fixture: one task's file run in the row's planted tree."""

    def __call__(
        self, task: str, **plant: Unpack[Plant]
    ) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
        """Run the task's file in a Go tree planted with `plant`."""
        ...


@pytest.fixture
def ran(
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> Ran:
    """Give a row its runner: a task's file in a Go tree under its tmp_path.

    Returns:
        The runner: the finished process, the temporary directory
        holding the tree (`tree/`), and one line per gobco call: the
        package, its arguments, and its `go`.

    """

    def run(
        task: str, **plant: Unpack[Plant]
    ) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
        environ = env()
        environ |= planted(store, tmp_path, environ.get("PATH", ""), **plant)
        as_mise = task_run(measuring_step(task))
        done = subprocess.run(
            as_mise.argv,
            cwd=tmp_path / "tree",
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )
        calls = (tmp_path / "gobco.log").read_text().splitlines()
        return done, tmp_path, calls

    return run


def test_check_measures_statements_beside_a_go_branches_line(ran: Ran) -> None:
    """A committed go-branches line changes nothing the gate runs."""
    done, tmp, calls = ran("coverage:check")
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:check: go leg holds its floor 90.0 (95.0%)\n"
        f"coverage:check: upload {tmp / 'reports' / 'coverage.txt'}\n"
    ) == done.stdout
    assert calls == EMPTY


def test_adopt_writes_a_derived_go_branches_line(ran: Ran) -> None:
    """Both legs measured; the file parses with the line derived."""
    done, tmp, calls = ran("coverage:adopt", floor=STARTED)
    assert done.returncode == 0, done.stderr
    assert (
        "coverage-floor: wrote .coverage-floor: go 90 (measured 95.0),"
        " go-branches 82.0 (measured 84.0)\n"
    ) in done.stdout
    parsed, problems = cf.parse((tmp / "tree" / ".coverage-floor").read_text())
    assert problems == EMPTY
    if parsed is None:
        pytest.fail("the adopted .coverage-floor did not parse")
    assert (
        cf.Held(Decimal("82.0"), Decimal("84.0"), None) == parsed.floors["go-branches"]
    )
    assert len(calls) == 2


def test_adopt_cannot_lower_the_go_branches_line(ran: Ran) -> None:
    """Below its floor, nothing is written."""
    done, tmp, _ = ran("coverage:adopt", counts="a=5/8 b=34/42")
    assert done.returncode == 1
    assert (
        "coverage:adopt:write: go-branches: measured 78.0% is below its floor 80.0%."
        in done.stderr
    )
    assert (tmp / "tree" / ".coverage-floor").read_text() == MAIN + BRANCH


def test_adopt_with_gobco_missing_writes_nothing(ran: Ran) -> None:
    """A Go tree's adoption owes the line; a missing gobco is red."""
    done, tmp, _ = ran("coverage:adopt", floor=STARTED, gobco="missing")
    assert done.returncode == 1
    assert "coverage:adopt:write: gobco missing — the belt pins it lazy" in done.stderr
    assert (tmp / "tree" / ".coverage-floor").read_text() == STARTED
