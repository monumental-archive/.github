"""The body of lint:msrv, run by its task (#1911).

Usage:
  belt msrv-lint

The command is lint:msrv's whole body (#2706): no tracked Cargo.toml is
its skip, said before any tool is asked for, so it comes under the
coverage and mutation legs (CONTRIBUTING, "A helper's language").

The plan is belt/msrv_plan.py's `checks`, called in process, and the
compile surface belt/gate_surface.py's, read in process; the steps every
Rust task's helper shares (the pgrx derivation and provisioning among
them) are belt/rust_task.py's. The task's reasoning for the rule
rides beside the task in mise/config.toml; the reasoning for each step
rides beside the step below.

Every workspace in the tree is held, not only the root's (#2011): the
roots are belt/rust_workspaces.py's, `mise ls rust` is read once, and
`workspace` runs each root's steps with `--manifest-path` naming it.
Every root, and every group in a root, runs even when an earlier one is
red; each finding about a member names its root as the subject, and the
closing count covers every root. A cargo-fuzz harness is compiled with
`--cfg fuzzing`, as cargo-fuzz builds it, and no other crate is (#2093,
#2930).

Run in the repository's root, with cargo, mise and the belt on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import os
import shutil
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    decoded,
    findings,
    gate_surface,
    msrv_plan,
    rust_task,
    rust_workspaces,
    selections,
)
from belt.rust_task import NO_CARGO, features, output, run
from belt.skipped import skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

TASK = "lint:msrv"
NO_MISE = "mise missing — the toolchain pins this reads are mise's"


def say(line: str) -> None:
    """Print one of the task's lines, before any command's own output."""
    print(f"{TASK}: {line}", flush=True)


def check(each: msrv_plan.Check, root: str, prepared: Mapping[str, str]) -> int:
    """Compile one group at the toolchain it names, at its pgrx major.

    A crate with feature flags of its own gets them INSTEAD of the
    gate's, never as well: they contradict each other. A pgrx group is
    `--no-default-features --features pgNN` at its one major, compiled
    in a subshell holding that major's ICU headers and Postgres (#1774,
    #1940); the rest compile with the gate's own features, a cargo-fuzz
    harness with `--cfg fuzzing` too, as cargo-fuzz builds it (#2093). A
    red
    compile is at the DERIVED number, which the plan has already held
    each promise to, so msrv_plan.py says what that means (#1850) and
    the remedy never reads as "raise the promise"; the status stays
    cargo's own.

    Returns:
        cargo's status.

    """
    if each.major is None:
        own, major = features(), None
    else:
        own = ["--no-default-features", "--features", f"pg{each.major}"]
        major = str(each.major)
    say(f"compiling at {each.toolchain}: {' '.join(each.specs)}")
    argv = [
        "cargo",
        "check",
        "--locked",
        "--manifest-path",
        root,
        *own,
        *(flag for spec in each.specs for flag in ("-p", spec)),
    ]
    status = rust_task.at_major(
        major,
        argv,
        {
            **prepared,
            **rust_workspaces.rustflags(os.environ, harness=each.harness),
            "RUSTUP_TOOLCHAIN": each.toolchain,
        },
    )
    if status != 0:
        msrv_plan.compile_failed(root, each.toolchain, each.specs)
    return status


def planned(root: str, listing: bytes) -> tuple[msrv_plan.Plan, list[int]]:
    """Read one workspace and plan its checks.

    `cargo fetch --locked` first, the lint:rust precedent, so nothing
    after it downloads. The whole locked graph, not --no-deps:
    msrv_plan.py derives each promise from what the dependencies declare
    (#1850), resolved with the gate's features, so an optional
    dependency the gate compiles is read and one it never enables is
    not. `listing` is `mise ls rust --json`, read once for every root.

    Returns:
        The plan, and the majors its extensions are built at.

    Raises:
        findings.RefusedError: a step failed, with its status.

    """
    at = ["--manifest-path", root]
    fetch = ["cargo", "fetch", "--locked", *at]
    status = run(fetch)
    if status != 0:
        raise findings.RefusedError(f"{' '.join(fetch)} exited {status}", status=status)
    graph = ["cargo", "metadata", "--format-version", "1", "--locked", *at, *features()]
    status, metadata = output(graph)
    if status != 0:
        raise findings.RefusedError(f"{' '.join(graph)} exited {status}", status=status)
    try:
        document = decoded.load_json(metadata)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            "cargo metadata did not give JSON", [str(bad)]
        ) from bad
    if not decoded.is_object(document):
        raise findings.RefusedError(cargo_workspace.NOT_AN_OBJECT)
    # belt/pgrx_env.py says, once, which major each extension is built at:
    # its highest, the same major lint:pg-clippy and fix:rust build it
    # at (#813, #1795). A pgrx crate cannot be compiled with
    # --all-features, so its own major rides the plan rather than this
    # task guessing.
    pairs, majors = rust_task.pgrx_pairs(gate_surface.surface(document))
    inputs = msrv_plan.Inputs(document, listing, MISE / "rust-floor.toml", root)
    return msrv_plan.checks(inputs, pairs), majors


class Compiled(NamedTuple):
    """What compiling went: the first red status, 0 for none, and the groups."""

    status: int
    groups: int


def compile_plan(
    plan: msrv_plan.Plan, root: str, prepared: Mapping[str, str]
) -> Compiled:
    """Compile each check, in the plan's order.

    Every group is compiled, an earlier red stopping none after it: no
    group reads another's result. Each red one is msrv_plan.py's
    finding, written by `check`.

    Returns:
        The first red compile's status, and how many groups were compiled.

    """
    status = 0
    for each in plan.checks:
        red = check(each, root, prepared)
        status = status or red
    return Compiled(status, len(plan.checks))


def workspace(root: str, listing: bytes) -> Compiled:
    """Plan one workspace's declared minimums and compile each.

    `root` is the workspace's manifest, as rust_workspaces.py names it.

    Returns:
        The compiles; a failed registration's status and no group. A
        workspace that could not be planned is `planned`'s refusal.

    """
    plan, majors = planned(root, listing)
    # Only when an extension is in the plan, so a repo without one pays
    # nothing.
    prepared: dict[str, str] = {}
    if any(each.major is not None for each in plan.checks):
        status, prepared = rust_task.register(majors)
        if status != 0:
            return Compiled(status, 0)
    return compile_plan(plan, root, prepared)


def every_root(roots: Sequence[str], listing: bytes) -> Compiled:
    """Run every workspace, an earlier red stopping none after it.

    A refusal is written here, and the next root still runs (#2675).

    Returns:
        The first red root's status, 0 for none, and the groups compiled
        across every root.

    """
    status = 0
    groups = 0
    for root in roots:
        try:
            done = workspace(root, listing)
        except findings.RefusedError as refused:
            refused.write()
            done = Compiled(refused.status, 0)
        status = status or done.status
        groups += done.groups
    return Compiled(status, groups)


def verified() -> Compiled:
    """Read the tree's workspaces and the pins once, then run every root.

    The roots and the pins are read whatever the other gave: neither
    reads the other, so a run missing both says both, the roots' first.

    Returns:
        every_root's.

    Raises:
        ExceptionGroup: the roots could not be named
            (rust_workspaces.py's group), or the pins could not be read
            (with mise's status), or both, in that order.

    """
    refused: list[Exception] = []
    roots: list[str] = []
    try:
        roots = rust_workspaces.resolved()
    except ExceptionGroup as unplaced:
        refused.append(unplaced)
    # Read once, before any workspace: the pins are the machine's, not a
    # workspace's.
    pins = ["mise", "ls", "rust", "--json"]
    status, listed = output(pins)
    if status != 0:
        refused.append(
            findings.RefusedError(f"{' '.join(pins)} exited {status}", status=status)
        )
    if refused:
        raise ExceptionGroup("the roots or the pins could not be read", refused)
    return every_root(roots, listed)


def main(argv: list[str]) -> int:
    """Hold every declared minimum to the toolchain it names.

    Returns:
        The task's status: 0 when skipped or every group compiled.

    Raises:
        ExceptionGroup: cargo or mise is missing, each one said.

    """
    argparse.ArgumentParser(
        prog="belt msrv-lint",
        description="Hold every declared minimum to the toolchain it names",
    ).parse_args(argv)
    if not selections.selected("cargo-manifests"):
        return skipped("no Cargo.toml tracked")
    # A repo with a Cargo.toml has rust pinned as a build input; cargo
    # absent is a broken toolchain, and skipping would be the
    # vacuous-success failure. The pins this reads are mise's own
    # account of them, so mise itself is an input. It is always present
    # inside a mise task; asserted anyway, because the alternative to a
    # red here is a check that silently sees no pins and calls a repo
    # unpinned. Neither tool needs the other, so a run missing both says
    # both, then is red once.
    missing = [
        findings.RefusedError(said)
        for tool, said in (("cargo", NO_CARGO), ("mise", NO_MISE))
        if shutil.which(tool) is None
    ]
    if missing:
        raise ExceptionGroup("a tool this reads is missing", missing)
    status, checked = verified()
    if status != 0:
        return status
    # Both directions printed, the lint:rust precedent: a run that
    # verified nothing must not read like a run that verified everything.
    if checked == 0:
        say("every declared minimum sits outside the gate's compile surface")
        say("nothing verified — the exclusions above are what to remove")
        return 0
    say(f"{checked} declared minimum(s) compiled at the toolchain they name")
    return 0
