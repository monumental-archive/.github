"""The floor's record held to the plan by ci.yml's own plan step (#1880).

The helper's own rows are tests/unit/test_coverage_floor.py's; these
read the canon's ci.yml and start a planted canon's `belt pgrx-plan`.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support
from tests.support import standins
from tests.support.coverage_floor import NO_OWNER, owned_record
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from tests.support import shared as support

# The canon tree this suite belongs to: its `mise/` and its workflows.
CANON = repo_support.CANON
# A mise that answers the planner's two calls: the pins, and their matrix.
MISE_STUB = (
    standins.NAMING
    + """\
case "$1 $2" in
  "-E pgrx") echo "${PLANT_PINS}" ;;
  "run --matrix") echo "${PLANT_MATRIX}" ;;
  *) exit 99 ;;
esac
"""
)
# A cargo that answers `metadata` with the planted workspace, and nothing else.
CARGO_STUB = """#!/usr/bin/env bash
[[ "$1 $2" == "metadata --no-deps" ]] || exit 99
cat "${PLANT_METADATA}"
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
        "pgrx-plan: the floor records pgrx-pg14, measured by the pgrx:14 job,"
        " and this run plans none (planned majors: 15,16,17,18)\n"
        + NO_OWNER.format(leg="pgrx-pg14"),
    ),
)


def plan_step() -> str:
    """Read the `plan` step's `run:` block out of the canon's ci.yml.

    Returns:
        The block, as bash runs it.

    """
    ci = workflow_yaml.document(CANON / ".github" / "workflows" / "ci.yml")
    steps = workflow_yaml.steps(workflow_yaml.jobs(ci)["plan"])
    (run,) = [step["run"] for step in steps if step.get("id") == "plan"]
    return decoded.as_str(run, "the plan step's run")


class ThePlanFeedsTheHelper:
    """`belt pgrx-plan`'s matrix, as the floor's reader is handed it (#1880).

    The rows the reader's own table holds are hand-written; these run
    the planner over an extension that declares pg15 to pg18 and pins
    each, so a format the two disagree on is red here. The canon's own
    gate cannot reach it: it has no pgrx crate. mise's own answers are
    tests/repo/test_pgrx_matrix.py's.
    """

    def __init__(
        self,
        tmp_path: Path,
        *,
        canon: repo_support.Canon,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant an extension at pg15 to pg18, and a mise that says it pins each."""
        self.plant_canon = canon
        self.make_env = env
        self.tmp = Path(str(tmp_path)).resolve()
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.canon = self.plant_canon(self.tmp / "canon")
        bins = self.tmp / "bin"
        store.plant(bins / "mise", MISE_STUB)
        store.toolchain(bins / "cargo", CARGO_STUB)
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        root = self.tree / "crates" / "ext"
        ext: dict[str, object] = {
            "id": f"path+file://{root}#ext@1.0.0",
            "name": "ext",
            "version": "1.0.0",
            "publish": None,
            "dependencies": [{"name": "pgrx"}],
            "features": {
                "default": ["pg18"],
                "pg_test": [],
                **{f"pg{m}": [f"pgrx/pg{m}"] for m in (15, 16, 17, 18)},
            },
            "targets": [{"kind": ["lib"], "crate_types": ["lib"]}],
            "manifest_path": f"{root}/Cargo.toml",
        }
        metadata = self.tmp / "metadata.json"
        document: dict[str, object] = {
            "packages": [ext],
            "workspace_members": [ext["id"]],
            "workspace_root": str(self.tree),
            "target_directory": str(self.tree / "target"),
        }
        metadata.write_text(json.dumps(document))
        python = str(Path(sys.executable).parent)
        self.output = self.tmp / "github-output"
        self.output.touch()
        self.env = self.make_env() | {
            "PATH": os.pathsep.join((str(bins), python, os.environ["PATH"])),
            "PLANT_METADATA": str(metadata),
            "PLANT_PINS": json.dumps([{"requested_version": pin} for pin in PINNED]),
            "PLANT_MATRIX": MATRIX,
            "GITHUB_OUTPUT": str(self.output),
            "CANON_PATH": str(self.canon),
        }
        for step in (["init", "-q"], ["add", "Cargo.toml"]):
            subprocess.run(["git", *step], cwd=self.tree, env=self.env, check=True)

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
    ("legs", "status", "err"),
    [pytest.param(legs, status, err, id=name) for name, legs, status, err in PLAN_ROWS],
)
def test_the_plan_step_writes_the_plan_and_holds_the_floor_to_it(
    the_plan_feeds_the_helper: ThePlanFeedsTheHelper,
    legs: str,
    status: int,
    err: str,
) -> None:
    """In the planted tree: mise's matrix is the output, and is in the log."""
    the_plan_feeds_the_helper.floor(legs)
    done = the_plan_feeds_the_helper.run_in_tree(["bash", "-c", plan_step()])
    assert status == done.returncode, done.stderr
    assert err == done.stderr
    assert done.stdout == f"pgrx legs planned: {MATRIX}\n"
    written = the_plan_feeds_the_helper.output.read_text()
    assert read_back(written) == [("pgrx", MATRIX)]
