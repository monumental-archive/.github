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

from belt import decoded, pgrx_postgres, pgrx_test
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support import standins
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from pathlib import Path


PACKAGE = pgrx_postgres.PACKAGE
PINNED = ("17.12.0", "19.0.0")
# An extension that declares both majors, as cargo reports it.
CARGO = """#!/usr/bin/env bash
: > "${0%/*}/ran"
cat << 'JSON'
{"packages": [{"id": "ext 1.0.0", "name": "ext", "version": "1.0.0",
"dependencies": [{"name": "pgrx"}], "features": {"pg17": [], "pg19": []},
"manifest_path": "/ext/Cargo.toml"}], "workspace_members": ["ext 1.0.0"],
"workspace_root": "/", "target_directory": "/target"}
JSON
"""
# The belt's Python, standing in: it says which cell and command a task
# file started.
PYTHON = """#!/usr/bin/env bash
[[ -f $2/belt/pgrx_test.py ]] || exit 98
echo "cell ${MISE_TASK_MATRIX:-none}: ${*:3}"
"""


class Scratch:
    """A repository with an extension at two majors, each pinned."""

    def __init__(self, tmp_path: Path, env: support.Env, store: standins.Store) -> None:
        """Plant the tree and an environment that reads no other config."""
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        tasks = json.dumps([str(repo_support.CANON / "mise" / "tasks")])
        (self.tree / "mise.toml").write_text(
            f"[settings]\nexperimental = true\n[task_config]\nincludes = {tasks}\n"
            f"{repo_support.TEMPLATE}"
        )
        self.pin("mise.pgrx.toml", PINNED)
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        bins = tmp_path / "bin"
        store.plant(bins / "python", PYTHON)
        store.plant(bins / "mise", standins.over(support.tool("mise")))
        store.toolchain(bins / "cargo", CARGO)
        # Where that cargo says it was started.
        self.ran = bins / "ran"
        self.env = env() | {
            "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "MISE_CONFIG_DIR": str(tmp_path / "mise-config"),
            "MISE_TRUSTED_CONFIG_PATHS": str(self.tree),
            "MISE_CEILING_PATHS": str(tmp_path),
            "MISE_TASK_RUN_AUTO_INSTALL": "false",
        }
        self.run(["git", "init", "-q"])
        self.run(["git", "add", "Cargo.toml"])

    def pin(self, config: str, versions: tuple[str, ...]) -> None:
        """Pin Postgres versions in one of the tree's configs."""
        with (self.tree / config).open("a") as out:
            out.write(f"[tools]\n{json.dumps(PACKAGE)} = {json.dumps(versions)}\n")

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

    def belt(self, command: str, **given: str) -> subprocess.CompletedProcess[str]:
        """Run a belt command in the tree.

        Returns:
            The finished process.

        """
        return subprocess.run(
            [sys.executable, "-I", str(repo_support.CANON), command],
            cwd=self.tree,
            env=self.env | given,
            capture_output=True,
            text=True,
        )

    def plan(self) -> str:
        """Run the planner as ci.yml's plan job does, which starts no cargo.

        Returns:
            The plan it wrote as the step's output.

        """
        output = self.tree.parent / "output"
        output.write_text("")
        done = self.belt("pgrx-plan", GITHUB_OUTPUT=str(output))
        assert (done.returncode, done.stderr) == (0, "")
        assert not self.ran.exists()
        [(name, plan)] = read_back(output.read_text())
        assert name == "pgrx"
        return plan

    def judged(self) -> subprocess.CompletedProcess[str]:
        """Hand the plan to `test:pgrx`'s command, as the gate's test leg does.

        Returns:
            The finished process.

        """
        plan = self.plan()
        done = self.belt("pgrx-test", ORG_PGRX_FANNED=plan)
        assert self.ran.exists()
        return done


@pytest.fixture
def scratch(tmp_path: Path, env: support.Env, store: standins.Store) -> Scratch:
    """Give each row its own Scratch.

    Returns:
        The row's Scratch.

    """
    return Scratch(tmp_path.resolve(), env, store)


def test_the_plans_matrix_is_the_trees_pinned_versions(scratch: Scratch) -> None:
    """A cell per pin of `mise.pgrx.toml`, in GitHub's form."""
    plan = scratch.plan()
    assert decoded.load_json(plan.encode()) == {
        "include": [{PACKAGE: pin} for pin in PINNED]
    }
    assert pgrx_postgres.planned(plan) == [17, 19]


def test_the_declared_majors_under_their_own_plan_are_green(scratch: Scratch) -> None:
    """What the two rows below are held against."""
    done = scratch.judged()
    assert done.returncode == 0, done.stderr


def test_a_crate_whose_plan_is_empty_is_red_in_the_test_leg(scratch: Scratch) -> None:
    """Pins of another environment are pins mise does not find in this one.

    The plan starts no job then, and says nothing: `pgrx-test` does, with
    the pinned cargo (#3568).
    """
    (scratch.tree / "mise.pgrx.toml").unlink()
    scratch.pin("mise.rust.toml", PINNED)
    assert scratch.plan() == "[]"
    done = scratch.judged()
    assert (done.returncode, done.stdout) == (1, "")
    assert (
        "the gate planned legs for majors []; the crate declares [17,19]\n"
    ) in done.stderr


def test_a_crate_whose_pins_differ_is_red_in_the_test_leg(scratch: Scratch) -> None:
    """A declared major with no pin is a major no job tests."""
    (scratch.tree / "mise.pgrx.toml").unlink()
    scratch.pin("mise.pgrx.toml", PINNED[1:])
    done = scratch.judged()
    assert (done.returncode, done.stdout) == (1, "")
    assert (
        "the gate planned legs for majors [19]; the crate declares [17,19]\n"
    ) in done.stderr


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
