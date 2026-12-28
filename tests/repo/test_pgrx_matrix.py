"""The pgrx fan-out over mise itself, on a tree that pins two Postgres (#3463).

The planner's own rows are tests/unit/test_pgrx_plan.py's, over a
stand-in mise. These run the mise the belt pins, on a scratch repository
that takes the canon's task files by path, because what they hold is
mise's: the versions it reads out of the tree's pins, the matrix it
prints for them, and the cell it tells each run it is.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import pgrx_postgres, pgrx_test
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

PACKAGE = pgrx_postgres.PACKAGE
PINNED = ("17.12.0", "19.0.0")
# The belt's Python, standing in: it says which cell and command a task
# file started.
PYTHON = """#!/usr/bin/env bash
[[ -f $2/belt/pgrx_test.py ]] || exit 98
echo "cell ${MISE_TASK_MATRIX:-none}: ${*:3}"
"""


class Scratch:
    """A repository that pins two Postgres and holds no crate."""

    def __init__(self, tmp_path: Path, env: support.Env, store: standins.Store) -> None:
        """Plant the tree and an environment that reads no other config."""
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.pin(PINNED)
        bins = tmp_path / "bin"
        store.plant(bins / "python", PYTHON)
        self.env = env() | {
            "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "MISE_CONFIG_DIR": str(tmp_path / "mise-config"),
            "MISE_TRUSTED_CONFIG_PATHS": str(self.tree),
            "MISE_CEILING_PATHS": str(tmp_path),
            "MISE_TASK_RUN_AUTO_INSTALL": "false",
        }
        self.run(["git", "init", "-q"])

    def pin(self, versions: tuple[str, ...]) -> None:
        """Write the tree's config, pinning these versions."""
        tasks = json.dumps([str(repo_support.CANON / "mise" / "tasks")])
        (self.tree / "mise.toml").write_text(
            "[settings]\nexperimental = true\n"
            f"[task_config]\nincludes = {tasks}\n"
            f"[tools]\n{json.dumps(PACKAGE)} = {json.dumps(versions)}\n"
        )

    def run(self, argv: list[str]) -> str:
        """Run a command in the tree.

        Returns:
            What it printed.

        """
        done = subprocess.run(
            argv, cwd=self.tree, env=self.env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    def plan(self) -> str:
        """Run the planner as ci.yml's plan job does.

        Returns:
            The plan.

        """
        canon = str(repo_support.CANON)
        return self.run([sys.executable, "-I", canon, "pgrx-plan"])


@pytest.fixture
def scratch(tmp_path: Path, env: support.Env, store: standins.Store) -> Scratch:
    """Give each row its own Scratch.

    Returns:
        The row's Scratch.

    """
    return Scratch(tmp_path.resolve(), env, store)


def test_the_plans_matrix_is_the_trees_pinned_versions(scratch: Scratch) -> None:
    """A cell per pin, in GitHub's form, with no crate to read majors from."""
    plan = scratch.plan()
    assert json.loads(plan) == {"include": [{PACKAGE: pin} for pin in PINNED]}
    assert pgrx_postgres.planned(plan) == [17, 19]


def test_a_tree_that_pins_none_plans_none(scratch: Scratch) -> None:
    """The empty list, which the job's `if:` and the reader both read as none."""
    scratch.pin(())
    assert scratch.plan() == "[]\n"


@pytest.mark.parametrize("versions", [PINNED, PINNED[1:]])
def test_the_matrix_runs_one_cell_a_version(
    scratch: Scratch, versions: tuple[str, ...]
) -> None:
    """As test:pgrx starts every pin's, and a row of the gate its own alone."""
    asked = ["run", "--continue-on-error", *pgrx_test.matrix(versions)]
    said = scratch.run([support.tool("mise"), *asked, pgrx_test.CELL])
    assert cells(said) == [
        f"cell {PACKAGE}@{version}: pgrx-test --cell" for version in versions
    ]


def test_the_task_itself_is_no_cell(scratch: Scratch) -> None:
    """test:pgrx's file starts the command that hands mise the pins."""
    said = scratch.run([support.tool("mise"), "run", "test:pgrx"])
    assert cells(said) == ["cell none: pgrx-test"]


def cells(said: str) -> list[str]:
    """Take what each cell's stand-in Python said, sorted: they run at once.

    Returns:
        One line per start, without mise's prefix.

    """
    return sorted(ln[ln.index("cell ") :] for ln in said.splitlines() if "cell " in ln)
