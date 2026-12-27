"""lint:gate-surface: every crate the publish path builds is compiled by the gate.

The task's comment in mise/config.toml has the invariant (#813); the
check is belt/gate_surface.py's `invariant`, and this is the command
that feeds it (#2191), the task's one command (#2706). It skips, by
name, where no .github/workflows/publish.yml is tracked, and where no
Cargo.toml is tracked outside vendor/. After those two guards, in order:

  a tracked Cargo.toml with no cargo on PATH is red: rust is a build
  input there, and skipping would be the vacuous success;
  cargo's own account of the workspace (belt/cargo_workspace.py's
  `workspace`) is gate_surface.py's surface, every member, checked
  against the stub's calls of publish.yml (belt/publish_stub.py), a stub
  that cannot be read refused by name; its finding is the task's;
  green says how many crates the gate compiles.

Usage:
  belt gate-surface-lint              (in the repository, from its root)

Exit 0 with one line; otherwise 1 on a finding, or cargo's status.
"""

import argparse
import shutil
from pathlib import Path

from belt import (
    findings,
    gate_surface,
    publish_stub,
    rust_task,
    selections,
    tracked,
)
from belt.rust_task import NO_CARGO
from belt.skipped import skipped

NAME = "lint:gate-surface"
STUB = ".github/workflows/publish.yml"


def main(argv: list[str]) -> int:
    """Hold the gate's compile surface to the publish path.

    Returns:
        0 when it covers it, or skipped.

    Raises:
        findings.RefusedError: no cargo, or the publish path builds a
            crate the gate does not compile.

    """
    argparse.ArgumentParser(
        prog="belt gate-surface-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(STUB):
        return skipped("no publish.yml, nothing is published from here")
    if not selections.selected("cargo-manifests"):
        return skipped("no Cargo.toml tracked")
    if shutil.which("cargo") is None:
        raise findings.RefusedError(NO_CARGO)
    surface = rust_task.surface()
    stub = Path(STUB)
    found = gate_surface.invariant(stub, publish_stub.publish_calls(stub), surface)
    if found:
        raise findings.RefusedError(
            "the publish path is not what the gate checks", found
        )
    print(
        f"{NAME}: {len(surface)} crate(s) compiled by the gate, and the publish path"
        " builds no others"
    )
    return 0
