"""lint:gate-surface: every crate the publish path builds is compiled by the gate.

The task's comment in mise/config.toml has the invariant (#813); the
check is belt/gate_surface.py's `--publish`, and this is the body that
feeds it (#2191). In order:

  no tracked .github/workflows/publish.yml is a skip: nothing is
  published from here;
  no tracked Cargo.toml outside vendor/ is a skip;
  a tracked Cargo.toml with no cargo on PATH is red: rust is a build
  input there, and skipping would be the vacuous success;
  cargo's own account of the workspace (`cargo metadata --no-deps
  --locked`) goes to gate_surface.py with CLIPPY_EXCLUDE and the stub,
  in this process; its finding is the task's;
  green says how many crates the gate compiles.

Usage:
  belt gate-surface-lint              (in the repository, from its root)

Exit 0 with one line; otherwise gate_surface.py's status, else cargo's.
"""

import argparse
import os
import shutil

from belt import findings, gate_surface, tracked
from belt.rust_task import NO_CARGO, call, output

NAME = "lint:gate-surface"
STUB = ".github/workflows/publish.yml"
MANIFESTS = (":!vendor/**", "Cargo.toml", "*/Cargo.toml")


def main(argv: list[str]) -> int:
    """Hold the gate's compile surface to the publish path.

    Returns:
        0 when it covers it, or skipped; else the first failure's status.

    """
    argparse.ArgumentParser(
        prog="belt gate-surface-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(STUB):
        print(f"{NAME}: no publish.yml, nothing is published from here, skipped")
        return 0
    if not tracked.tracked(*MANIFESTS):
        print(f"{NAME}: no Cargo.toml tracked, skipped")
        return 0
    cargo = shutil.which("cargo")
    if cargo is None:
        findings.finding("", NO_CARGO)
        return 1
    meta_status, meta = output([
        cargo,
        "metadata",
        "--no-deps",
        "--format-version",
        "1",
        "--locked",
    ])
    exclude = os.environ.get("CLIPPY_EXCLUDE", "")
    status, surface = call(
        gate_surface.main, ["--exclude", exclude, "--publish", STUB], meta
    )
    if status or meta_status:
        return status or meta_status
    count = sum(1 for line in surface.splitlines() if line.split("\t")[0] == "crate")
    print(
        f"{NAME}: {count} crate(s) compiled by the gate, and the publish path"
        " builds no others"
    )
    return 0
