"""`coverage-floor planned` fed by the real producer and ci.yml's plan step (#1880).

The helper's own rows are tests/unit/test_coverage_floor.py's; these
read the canon's ci.yml and start a planted canon's `belt pgrx-plan`.
"""

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_floor as cf
from belt import launcher
from tests.repo import support as repo_support
from tests.support.coverage_floor import NO_OWNER, owned_record

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

# The canon tree this suite belongs to: its `mise/` and its workflows.
CANON = repo_support.CANON
# The `plan` job's step, exactly as ci.yml runs it.
PLAN_STEP = re.compile(r"^ {8}id: plan\n {8}run: \|\n((?: {10}.*\n)*)", re.MULTILINE)
# A mise that answers the planner's two calls, the pins and their matrix,
# and starts the planted canon's Python where the step runs `belt`.
MISE_STUB = """#!/usr/bin/env bash
case "$1 $2" in
  "ls --current") echo "${PLANT_PINS}" ;;
  "run belt") exec "${PLANT_PYTHON}" -I "${PLANT_CANON}" "${@:4}" ;;
  "run --matrix") echo "${PLANT_MATRIX}" ;;
  *) exit 99 ;;
esac
"""
PINNED = ("15.20.0", "16.16.0", "17.12.0", "18.7.0")
MATRIX = json.dumps({
    "include": [{"aqua:theseus-rs/postgresql-binaries": pin} for pin in PINNED]
})


# Each record the plan rows plant, and what `planned` says of it:
# (name, legs, status, stderr).
PLAN_ROWS: tuple[tuple[str, str, int, str], ...] = (
    (
        "every planned major recorded",
        "rust pgrx-pg15 pgrx-pg16 pgrx-pg17 pgrx-pg18",
        0,
        "",
    ),
    (
        "a recorded major the plan does not make",
        "rust pgrx-pg14 pgrx-pg15",
        1,
        "coverage-floor: the floor records pgrx-pg14, measured by the pgrx:14 job,"
        " and this run plans none (planned majors: 15,16,17,18)\n"
        + NO_OWNER.format(leg="pgrx-pg14"),
    ),
)


def plan_step() -> str:
    """Read the `plan` step's `run:` block out of the canon's ci.yml.

    Returns:
        The block, dedented, as bash runs it.

    Raises:
        LookupError: the step is gone.

    """
    text = (CANON / ".github" / "workflows" / "ci.yml").read_text()
    found = PLAN_STEP.search(text)
    if found is None:
        msg = "no `id: plan` step with a `run: |` block in ci.yml"
        raise LookupError(msg)
    return textwrap.dedent(found.group(1))


class ThePlanFeedsTheHelper:
    """`belt pgrx-plan`'s real output, read by `planned` as the plan passes it (#1880).

    The rows the helper's own table holds are hand-written; these run
    the producer over a tree that pins Postgres 15 to 18 and hand its
    stdout on, so a format the two disagree on is red here. The canon's
    own gate cannot reach it: the canon pins no Postgres. mise's own
    answers are tests/repo/test_pgrx_matrix.py's.
    """

    def __init__(
        self,
        tmp_path: Path,
        *,
        canon: repo_support.Canon,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant a tree and a mise that says it pins Postgres 15 to 18."""
        self.plant_canon = canon
        self.make_env = env
        self.tmp = Path(str(tmp_path)).resolve()
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.canon = self.plant_canon(self.tree / ".org-canon")
        bins = self.tmp / "bin"
        store.plant(bins / "mise", MISE_STUB)
        self.output = self.tmp / "github-output"
        self.output.touch()
        self.env = self.make_env() | {
            "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
            "PLANT_PYTHON": sys.executable,
            "PLANT_CANON": str(self.canon),
            "PLANT_PINS": json.dumps([{"requested_version": pin} for pin in PINNED]),
            "PLANT_MATRIX": MATRIX,
            "GITHUB_OUTPUT": str(self.output),
        }

    def run_in_tree(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        """Run a command in the planted tree.

        Returns:
            The finished process.

        """
        return subprocess.run(
            argv,
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def floor(self, legs: str) -> None:
        """Commit a floor recording `legs` to the planted tree."""
        (self.tree / ".coverage-floor").write_text(owned_record(legs))


@pytest.fixture
def the_plan_feeds_the_helper(
    tmp_path: Path,
    canon: repo_support.Canon,
    env: support.Env,
    store: standins.Store,
) -> ThePlanFeedsTheHelper:
    """Give each row its own ThePlanFeedsTheHelper.

    Returns:
        The row's ThePlanFeedsTheHelper.

    """
    return ThePlanFeedsTheHelper(tmp_path, canon=canon, env=env, store=store)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param((legs, status, err), id=name)
        for name, legs, status, err in PLAN_ROWS
    ],
)
def test_the_producers_stdout_is_the_helpers_input(
    row: tuple[str, int, str],
    the_plan_feeds_the_helper: ThePlanFeedsTheHelper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`belt pgrx-plan`'s literal stdout, given to `planned --majors-json`."""
    legs, status, err = row
    plan = the_plan_feeds_the_helper.run_in_tree([
        sys.executable,
        "-I",
        str(the_plan_feeds_the_helper.canon),
        "pgrx-plan",
    ])
    assert plan.returncode == 0, plan.stderr
    assert plan.stdout == f"{MATRIX}\n"
    the_plan_feeds_the_helper.floor(legs)
    capfd.readouterr()
    for key, value in the_plan_feeds_the_helper.env.items():
        monkeypatch.setenv(key, value)
    # ci.yml's plan step runs under no task: the command names it.
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.chdir(the_plan_feeds_the_helper.tree)
    monkeypatch.setattr(sys, "argv", ["coverage-floor"])
    said = launcher.ended(lambda: cf.main(["planned", "--majors-json", plan.stdout]))
    out, wrote = capfd.readouterr()
    assert (status, "", err) == (said, out, wrote)


@pytest.mark.parametrize(
    ("legs", "status", "err"),
    [pytest.param(legs, status, err, id=name) for name, legs, status, err in PLAN_ROWS],
)
def test_the_plan_step_hands_the_producer_to_the_helper(
    the_plan_feeds_the_helper: ThePlanFeedsTheHelper,
    legs: str,
    status: int,
    err: str,
) -> None:
    """ci.yml's own `plan` step, producer to helper, in the planted tree."""
    the_plan_feeds_the_helper.floor(legs)
    done = the_plan_feeds_the_helper.run_in_tree(["bash", "-c", plan_step()])
    assert status == done.returncode, done.stderr
    assert err == done.stderr


@pytest.mark.usefixtures("the_plan_feeds_the_helper")
def test_the_plan_step_passes_the_matrix_verbatim() -> None:
    """No parameter expansion takes the plan's JSON apart in the step."""
    body = plan_step()
    expansions = [m.group(0) for m in re.finditer(r"\$\{[^}]*pgrx[^}]*\}", body)]
    verbatim: list[str] = ["${pgrx}"] * len(expansions)
    assert verbatim == expansions
    assert 'planned \\\n  --majors-json "${pgrx}"\n' in body
