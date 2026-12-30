"""Plan the matrix the gate's pgrx job fans out over (#1148, #3463).

Org canon, run by ci.yml's `plan` job. The matrix is mise's own, `mise
run --matrix-json` for `test:pgrx:major` at the Postgres versions the
repository pins, in the form GitHub's `strategy.matrix` takes:

    {"include":[{"aqua:theseus-rs/postgresql-binaries":"18.7.0"}]}

or `[]` where the repository's `pgrx` environment pins none, and then
mise is not asked: it ends in an error on a matrix of nothing.
It is the step's output `pgrx`, on one line as mise writes it, and is said
in the log. `test:pgrx`'s `ORG_PGRX_FANNED` reads it as it is, and so does
the floor's record here, held to the majors planned
(coverage_floor.planned), both through pgrx_postgres.py's one reader
(#1880).

THE PINS ALONE, AND NO CARGO (#3568). The jobs exist before any toolchain
is installed, so nothing here can say which majors the crate declares, and
the runner's own cargo is not the repository's. The gate's test leg says it,
with the pinned one: `belt pgrx-test` is handed this plan and is red on any
difference from the declared majors, a plan of `[]` among them.
"""

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

from belt import coverage_floor, decoded, inputs, pgrx_env, pgrx_test, workflow_command

if TYPE_CHECKING:
    from collections.abc import Sequence


def drawn(versions: Sequence[str]) -> str:
    """Ask mise for the matrix of these Postgres versions.

    Returns:
        The matrix, as mise prints it.

    """
    asked = [
        "mise",
        "run",
        *pgrx_test.matrix(versions),
        "--matrix-json",
        pgrx_test.CELL,
    ]
    matrix = pgrx_env.captured(
        asked,
        os.environ,  # pragma: no mutate -- None gives mise this process's environment too
    )
    return decoded.load_text(matrix).removesuffix("\n")


def main(argv: list[str]) -> int:
    """Write the fan-out's matrix, as mise prints it, and hold the floor to it.

    A mise that refuses ends the command at the launcher (#2675), and so
    does a floor recording a leg no planned job owns, by its name.

    Returns:
        0.

    """
    argparse.ArgumentParser(
        prog="belt pgrx-plan",
        description="the matrix of Postgres versions the gate's pgrx job runs",
    ).parse_args(argv)
    file = Path(inputs.required("GITHUB_OUTPUT"))
    versions = pgrx_test.pins(
        os.environ,  # pragma: no mutate -- None gives mise this process's environment too
    )
    matrix = drawn(versions) if versions else "[]"
    workflow_command.assign(file, {"pgrx": matrix})
    workflow_command.say(f"pgrx legs planned: {matrix}")
    return coverage_floor.planned(matrix)
