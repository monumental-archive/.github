"""Say which workspace members a release leaves out, stated once (#2960).

Org canon: docs/release.md, "A fuzz harness is outside every release
class".

The Rust classes build the whole workspace minus two kinds of member:

- each one the caller's `exclude` names, which the runner cannot
  compile: the pgrx-extension crate above all, which builds only inside
  its Postgres container;
- each cargo-fuzz harness, by cargo-fuzz's own marker as
  belt/gate_surface.py decodes it. A harness is test tooling for whoever
  clones the repository: no class ships it, and it need not compile
  without the `fuzzing` cfg that only cargo-fuzz sets. No caller names
  it.

`left_out` is the one answer. `belt rust-build` takes its scope from it
in process; this command prints it as `EXCLUDE_FLAGS=--exclude a
--exclude b`, or `EXCLUDE_FLAGS=` when nothing is left out, for the step
to append to GITHUB_ENV, where the `cargo test` steps and
belt/release/package_crates.py read it.

Inputs are environment variables:

  EXCLUDE   the caller's `exclude`: comma-separated workspace members,
            stated and possibly blank

Exit status: 0 printed, else the refusal's.
"""

import argparse

from belt import cargo_workspace, gate_surface, inputs


def left_out(document: dict[str, object], exclude: str) -> list[str]:
    """Name the workspace members a release leaves out.

    Args:
        document: cargo's account of the workspace.
        exclude: the caller's comma-separated `exclude`.

    Returns:
        Each member the caller names and each cargo-fuzz harness, once,
        in cargo's order.

    """
    named = {name.strip() for name in exclude.split(",")}
    return [
        member.name
        for member in gate_surface.members(gate_surface.metadata(document))
        if member.harness or member.name in named
    ]


def flags(names: list[str]) -> list[str]:
    """Spell members left out as cargo's own flags.

    Returns:
        `--exclude <name>` for each, as arguments.

    """
    return [flag for name in names for flag in ("--exclude", name)]


def main(argv: list[str]) -> int:
    """Print the release's exclusion flags as one GITHUB_ENV line.

    EXCLUDE not set, and a workspace cargo cannot describe, end it at
    the launcher (`inputs.stated`'s refusal, `workspace`'s).

    Returns:
        0, the line printed.

    """
    argparse.ArgumentParser(
        prog="belt exclude-flags",
        description="Print EXCLUDE_FLAGS, the members a Rust release leaves out",
    ).parse_args(argv)
    exclude = inputs.stated("EXCLUDE")
    names = left_out(cargo_workspace.workspace(), exclude)
    print(f"EXCLUDE_FLAGS={' '.join(flags(names))}")
    return 0
