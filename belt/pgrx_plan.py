"""Print the matrix the gate's pgrx job fans out over (#1148, #3463).

Org canon, run by ci.yml's `plan` job. The matrix is mise's own, `mise
run --matrix-json` for `test:pgrx:major` at the Postgres versions the
repository pins, in the form GitHub's `strategy.matrix` takes:

    {"include":[{"aqua:theseus-rs/postgresql-binaries":"18.7.0"}]}

or `[]` where the repository's `pgrx` environment pins none, and then
mise is not asked: it ends in an error on a matrix of nothing.
`coverage-floor planned` and `test:pgrx`'s `ORG_PGRX_FANNED` read it as
it is, through pgrx_postgres.py's one reader (#1880).

THE PINS ALONE, AND NO CARGO (#3568). The jobs exist before any toolchain
is installed, so nothing here can say which majors the crate declares, and
the runner's own cargo is not the repository's. The gate's test leg says it,
with the pinned one: `belt pgrx-test` is handed this plan and is red on any
difference from the declared majors, a plan of `[]` among them.
"""

import argparse
import os

from belt import pgrx_env, pgrx_test


def main(argv: list[str]) -> int:
    """Print the fan-out's matrix, as mise prints it.

    A mise that refuses ends the command at the launcher (#2675).

    Returns:
        0.

    """
    argparse.ArgumentParser(
        prog="belt pgrx-plan",
        description="the matrix of Postgres versions the gate's pgrx job runs",
    ).parse_args(argv)
    versions = pgrx_test.pins(
        os.environ,  # pragma: no mutate -- None gives mise this process's environment too
    )
    if not versions:
        print("[]")
        return 0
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
    print(matrix.decode(), end="")
    return 0
