"""Print the matrix the gate's pgrx job fans out over (#1148, #3463).

Org canon, run by ci.yml's `plan` job. The matrix is mise's own, `mise
run --matrix-json` for `test:pgrx:major` at the Postgres versions the
repository pins, in the form GitHub's `strategy.matrix` takes:

    {"include":[{"aqua:theseus-rs/postgresql-binaries":"18.7.0"}]}

or `[]` where the tree has no pgrx extension, and then mise is not
asked: it ends in an error on a matrix of nothing. Whether there is one
is gate_surface.py's answer and never the pins': an extension whose pins
mise does not find is red here. `coverage-floor planned` and `test:pgrx`'s
`ORG_PGRX_FANNED` read it as it is, through pgrx_postgres.py's one
reader (#1880).

CHEAP ON PURPOSE, AND THEREFORE NOT TRUSTED. The jobs exist before any
toolchain is installed, so this asks the runner's own cargo which majors
the crate declares. The gate's main job asks again with the pinned one,
where `belt pgrx-test` reds on any difference: an unpinned tool can make
a gate fail and can never make one pass.
"""

import argparse
import os
import shutil

from belt import findings, pgrx_env, pgrx_test, tracked


def main(argv: list[str]) -> int:
    """Print the fan-out's matrix, as mise prints it.

    A cargo or a mise that refuses, and pins that are not the declared
    majors, end the command at the launcher (#2675).

    Returns:
        0.

    Raises:
        findings.RefusedError: a Cargo.toml is tracked and cargo is not
            on this runner.

    """
    argparse.ArgumentParser(
        prog="belt pgrx-plan",
        description="the matrix of Postgres versions the gate's pgrx job runs",
    ).parse_args(argv)
    if not tracked.has("Cargo.toml"):
        print("[]")
        return 0
    if shutil.which("cargo") is None:
        raise findings.RefusedError(
            "cargo is not on this runner, so the fan-out cannot be planned"
        )
    declared = pgrx_test.derive().declared
    if not declared:
        print("[]")
        return 0
    versions = pgrx_test.pinned_versions(
        os.environ,  # pragma: no mutate -- None gives mise this process's environment too
        declared,
    )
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
