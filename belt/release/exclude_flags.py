"""Say which workspace members a release leaves out, stated once (#2960).

Org canon: docs/release.md, "What a Rust release leaves out is derived"
and "A fuzz harness is outside every release class".

The Rust classes build on the runner, the crate class the whole
workspace and the binary class its default members (#3330), minus two
kinds of member, each read from cargo's own account of the workspace, as
belt/gate_surface.py decodes it, and never named by a caller (#2966):

- each pgrx extension, a member that depends on `pgrx` and declares
  Postgres majors: it builds only inside its Postgres container, by the
  pgrx-extension class;
- each cargo-fuzz harness, by cargo-fuzz's own marker. A harness is test
  tooling for whoever clones the repository: no class ships it, and it
  need not compile without the `fuzzing` cfg that only cargo-fuzz sets.

`left_out` is the one answer. `belt rust-build` and `belt
package-crates` take it in process; this command writes it to GITHUB_ENV
as `EXCLUDE_FLAGS`, `--exclude a --exclude b`, or empty when nothing is
left out, where the crate class's `cargo test` step reads it.

Exit status: 0 written, else the refusal's.
"""

import argparse
from pathlib import Path

from belt import cargo_workspace, gate_surface, inputs, workflow_command


def left_out(document: dict[str, object]) -> list[str]:
    """Name the workspace members a release leaves out.

    Returns:
        Each pgrx extension and each cargo-fuzz harness, in cargo's
        order.

    """
    return [
        crate.name
        for crate in gate_surface.surface(document)
        if crate.majors or crate.harness
    ]


def harnesses(document: dict[str, object]) -> list[str]:
    """Name the workspace's cargo-fuzz harnesses, which no class packages.

    Returns:
        Each harness, in cargo's order.

    """
    return [crate.name for crate in gate_surface.surface(document) if crate.harness]


def flags(names: list[str]) -> list[str]:
    """Spell members left out as cargo's own flags.

    Returns:
        `--exclude <name>` for each, as arguments.

    """
    return [flag for name in names for flag in ("--exclude", name)]


def main(argv: list[str]) -> int:
    """Set the release's exclusion flags for the job's later steps.

    A workspace cargo cannot describe ends it at the launcher
    (`workspace`'s refusal).

    Returns:
        0, the variable written.

    """
    argparse.ArgumentParser(
        prog="belt exclude-flags",
        description="Set EXCLUDE_FLAGS, the members a Rust release leaves out",
    ).parse_args(argv)
    names = left_out(cargo_workspace.workspace())
    workflow_command.assign(
        Path(inputs.required("GITHUB_ENV")), {"EXCLUDE_FLAGS": " ".join(flags(names))}
    )
    return 0
