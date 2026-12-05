"""lint:gate-surface: every crate the publish path builds is compiled by the gate.

The task's comment in mise/config.toml has the invariant (#813); the
check is belt/gate_surface.py's `invariant`, and this is the body that
feeds it (#2191). The task keeps its two skips, no tracked
.github/workflows/publish.yml and no tracked Cargo.toml outside vendor/,
so the gate-tools table reads them (mise/gate-tools.toml, #1410). After
them, in order:

  a tracked Cargo.toml with no cargo on PATH is red: rust is a build
  input there, and skipping would be the vacuous success;
  cargo's own account of the workspace (belt/cargo_workspace.py's
  `workspace`) is gate_surface.py's surface, CLIPPY_EXCLUDE held out,
  checked against the stub; its finding is the task's;
  green says how many crates the gate compiles.

Usage:
  belt gate-surface-lint              (in the repository, from its root)

Exit 0 with one line; otherwise 1 on a finding, or cargo's status.
"""

import argparse
import shutil
from pathlib import Path

from belt import findings, gate_surface, rust_task
from belt.rust_task import NO_CARGO

NAME = "lint:gate-surface"
STUB = ".github/workflows/publish.yml"


def main(argv: list[str]) -> int:
    """Hold the gate's compile surface to the publish path.

    Returns:
        0 when it covers it, or skipped; else the first failure's status.

    """
    argparse.ArgumentParser(
        prog="belt gate-surface-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    cargo = shutil.which("cargo")
    if cargo is None:
        findings.finding("", NO_CARGO)
        return 1
    status, surface = rust_task.surface(cargo)
    if status != 0:
        return status
    found = gate_surface.invariant(Path(STUB), surface, rust_task.held())
    if found:
        findings.finding("", "the publish path is not what the gate checks", found)
        return 1
    count = sum(1 for crate in surface if not crate.excluded)
    print(
        f"{NAME}: {count} crate(s) compiled by the gate, and the publish path"
        " builds no others"
    )
    return 0
