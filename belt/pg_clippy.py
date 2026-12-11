"""The body of lint:pg-clippy, run by its task (#1911).

Usage:
  belt pg-clippy

The task is this one command (#2706): its guard, a tracked Cargo.toml,
and its skip line are here with the rest, so they come under the
coverage and mutation legs (CONTRIBUTING, "A helper's language").

The crate this lints is the one the gate never compiled (#813): the
task's comment carries that history. The plumbing it shares with
lint:rust and fix:rust — the compile surface, the pgrx provisioning
and the per-major subshell — is belt/rust_task.py's, which calls
belt/pgrx_env.py rather than restating it, and the clippy ladder is
belt/clippy_ladder.py's, so all three tasks build an extension the
same way and lint it at one level.

It runs once per workspace the tree tracks (#2004), the roots named by
belt/rust_workspaces.py, so an extension outside the root workspace is
linted like one inside it.

Run in the repository's root, with cargo, rustup and the belt on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import os
import shutil
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    clippy_ladder,
    findings,
    rust_task,
    rust_workspaces,
    selections,
)
from belt.skipped import skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from belt.gate_surface import Crate


def derive(
    where: Sequence[str],
) -> tuple[int, list[tuple[Crate, int]], list[int]]:
    """Derive one workspace's extensions, each at its highest major.

    One step per derivation: a failed one is never read as a workspace
    with no extension, which would skip clean having checked nothing.
    Each extension's major, and the majors to register, come from
    belt/pgrx_env.py, written once for every task that builds one (#1795).

    Returns:
        The status, `(crate, major)` per extension, and the majors.

    """
    status = rust_task.run(["cargo", "fetch", "--locked", *where])
    if status != 0:
        return status, [], []
    # Every workspace is linted past a red one, a workspace cargo cannot
    # read among them: its status, and the next.
    try:
        found = rust_task.surface(where)
    except findings.RefusedError as refused:
        refused.write()
        return refused.status, [], []
    pairs, majors = rust_task.pgrx_pairs(found)
    return 0, pairs, majors


class Linted(NamedTuple):
    """What one workspace's pass did: a red one linted nothing."""

    status: int
    extensions: int = 0


def workspace(root: str) -> Linted:
    """Lint each pgrx extension of one workspace at its highest major.

    `root` is the workspace's root manifest, handed to every cargo
    command that reads it as `--manifest-path`.

    Returns:
        The workspace's status, and how many extensions it linted.

    """
    where = ("--manifest-path", root)
    status, pairs, majors = derive(where)
    if status != 0 or not pairs:
        return Linted(status)
    # clippy is a rustup COMPONENT of the repo's own pin, asserted with a
    # remedy and never installed mid-run — the lint:rust reasoning
    # verbatim.
    if not rust_task.has(rust_task.installed_components(), "clippy"):
        findings.finding(
            "",
            "clippy component missing — declare it with the rust pin in mise.toml:",
            [rust_task.PIN],
        )
        return Linted(1)
    os.environ["CLIPPY_CONF_DIR"] = str(MISE)
    # The SDK, and every major's ICU headers and Postgres pin checked
    # (#1774, #1940).
    status, prepared = rust_task.register(majors)
    if status != 0:
        return Linted(status)
    return lint_each(root, pairs, prepared)


def lint_each(
    root: str,
    pairs: list[tuple[Crate, int]],
    prepared: Mapping[str, str],
) -> Linted:
    """Run clippy on each extension at its own major, then say so.

    The org's one ladder rides clippy's `--`: a pgrx crate is linted
    at exactly what every crate is (#1995).

    Returns:
        The first red clippy's status, else 0, and how many it linted.

    """
    where = ("--manifest-path", root)
    linted = ""
    for crate, major in pairs:
        linted += f" {crate.name}(pg{major})"
        # `--no-deps` is load-bearing: without it clippy also lints the
        # workspace's other crates under --no-default-features, where
        # their lint expectations do not fire. In a subshell holding its
        # own major's ICU headers and Postgres, so none reaches the next.
        status = rust_task.at_major(
            str(major),
            [
                "cargo",
                "clippy",
                "-p",
                crate.spec,
                *where,
                "--no-deps",
                "--all-targets",
                "--locked",
                "--keep-going",
                "--no-default-features",
                "--features",
                f"pg{major}",
                "--",
                *clippy_ladder.flags(),
            ],
            prepared,
        )
        if status != 0:
            return Linted(status)
    print(f"lint:pg-clippy: {root}: {len(pairs)} extension(s) linted:{linted}")
    return Linted(0, len(pairs))


def main(argv: list[str]) -> int:
    """Run the task's body.

    Returns:
        The task's status: 0 on a skip or a pass, a red workspace's
        otherwise; 2 on a usage error.

    Raises:
        findings.RefusedError: Cargo.toml is tracked and cargo is not on
            PATH.

    """
    argparse.ArgumentParser(
        prog="belt pg-clippy", description="Run the task's body"
    ).parse_args(argv)
    if not selections.selected("cargo-manifests"):
        return skipped("no Cargo.toml tracked")
    if shutil.which("cargo") is None:
        raise findings.RefusedError(rust_task.NO_CARGO)
    trees = rust_workspaces.resolved()
    if trees is None:
        return 1
    # EVERY WORKSPACE IN THE TREE (#2004), each run even when an earlier
    # one is red; the task exits with the last red status.
    passes = [workspace(root) for root in trees]
    status = 0
    for done in passes:
        status = done.status or status
    if status != 0:
        return status
    if not any(done.extensions for done in passes):
        return skipped("no pgrx extension tracked")
    print(
        "lint:pg-clippy: clean at every group"
        f" (restriction minus {len(clippy_ladder.CONTRADICTIONS)} named"
        " contradictions)"
    )
    return 0
