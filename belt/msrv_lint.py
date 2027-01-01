"""The body of lint:msrv, run by its task (#1911).

Usage:
  belt msrv-lint

The command is lint:msrv's whole body (#2706): no tracked Cargo.toml is
its skip, said before any tool is asked for, so it comes under the
coverage and mutation legs (CONTRIBUTING, "A helper's language").

The plan is belt/msrv_plan.py's `checks`, called in process, and the
compile surface belt/gate_surface.py's, read in process; the steps every
Rust task's helper shares (the pgrx derivation and provisioning among
them) are belt/rust_task.py's. The reasoning for the
rule is in the task's file; the reasoning for each step rides beside the
step below.

Every workspace in the tree is held, not only the root's (#2011): the
roots are belt/rust_workspaces.py's, `mise ls rust` is read once, and
`workspace` runs each root's steps with `--manifest-path` naming it.
Every root, and every group in a root, runs even when an earlier one is
red; each finding about a member names its root as the subject, and the
closing count covers every root. A cargo-fuzz harness is compiled with
`--cfg fuzzing`, as cargo-fuzz builds it, and no other crate is (#2093,
#2930).

Run in the repository's root, with cargo pinned and the belt on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import os
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    findings,
    gate_surface,
    msrv_plan,
    pinned,
    rust_task,
    rust_workspaces,
    selections,
    workflow_command,
)
from belt.rust_task import features, output, run
from belt.skipped import skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from collections import Counter
    from collections.abc import Mapping, Sequence

TASK = "lint:msrv"


def say(line: str) -> None:
    """Print one of the task's lines, before any command's own output."""
    workflow_command.say(f"{TASK}: {line}")


def built_with(major: int | None) -> list[str]:
    """Take the feature words one member is compiled with, and derived by.

    A crate with feature flags of its own gets them INSTEAD of the
    gate's, never as well: they contradict each other. `major` is the
    Postgres a pgrx extension is built at, None for every other crate.
    What is promised is what is compiled, so `cargo tree` and `cargo
    check` are both asked with these (#4000).

    Returns:
        The words.

    """
    if major is None:
        return features()
    return ["--no-default-features", "--features", f"pg{major}"]


def check(each: msrv_plan.Check, root: str, prepared: Mapping[str, str]) -> int:
    """Compile one group at the toolchain it names, at its pgrx major.

    The features are `built_with`'s. A pgrx group is compiled in a
    subshell holding its one major's ICU headers and Postgres (#1774,
    #1940), and a cargo-fuzz harness with `--cfg fuzzing` too, as
    cargo-fuzz builds it (#2093). A
    red compile is at the DERIVED number, which the plan has already
    held each promise to, so msrv_plan.py says what that means (#1850)
    and the remedy never reads as "raise the promise"; the status stays
    cargo's own.

    Returns:
        cargo's status.

    """
    say(f"compiling at {each.toolchain}: {' '.join(each.specs)}")
    argv = [
        pinned.toolchain("cargo"),
        "check",
        "--locked",
        "--manifest-path",
        root,
        *built_with(each.major),
        *(flag for spec in each.specs for flag in ("-p", spec)),
    ]
    status = rust_task.at_major(
        None if each.major is None else str(each.major),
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
    after it downloads. Every package the lock holds, not --no-deps:
    msrv_plan.py derives each promise from what the dependencies declare
    (#1850). Which of them a member is built with is `cargo tree`'s
    answer, asked for each member that publishes, with the features it
    is compiled with and for every target (#4000). The packages are read
    with every feature on, whatever those are, so that none a tree lists
    is missing from them: with a feature off, `cargo metadata` leaves out
    what it alone needs (cargo 1.100.1). `listing` is `mise ls rust
    --json`, read once for every root.

    Returns:
        The plan, and the majors its extensions are built at.

    Raises:
        findings.RefusedError: a step failed, with its status.

    """
    at = ["--manifest-path", root]
    fetch = [pinned.toolchain("cargo"), "fetch", "--locked", *at]
    status = run(fetch)
    if status != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(fetch)} exited {status}", status=status
        )
    document = cargo_workspace.metadata([
        "--format-version",
        "1",
        "--locked",
        *at,
        "--all-features",
    ])
    # belt/pgrx_env.py says, once, which major each extension is built at:
    # its highest, the same major lint:pg-clippy and fix:rust build it
    # at (#813, #1795). A pgrx crate cannot be compiled with
    # --all-features, so its own major rides the plan rather than this
    # task guessing.
    pairs, majors = rust_task.pgrx_pairs(gate_surface.surface(document))
    built_at = {crate.spec: major for crate, major in pairs}

    def tree(spec: str) -> Counter[tuple[str, str]]:
        asked = [*at, *built_with(built_at.get(spec))]
        return cargo_workspace.tree([spec], "normal,build", "all", asked)

    floor = MISE / "rust-floor.toml"
    inputs = msrv_plan.Inputs(document, tree, listing, floor, root)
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
    """Read the pins and the tree's workspaces once, then run every root.

    The pins and the roots are read whatever the other gave: neither
    reads the other, so a run missing both says both, the roots' first.

    Returns:
        every_root's.

    Raises:
        ExceptionGroup: the roots could not be named
            (rust_workspaces.py's group), or the pins could not be read
            (with mise's status), or both, in that order.

    """
    # Read once, before any workspace: the pins are the machine's, not a
    # workspace's.
    pins = ["mise", "ls", "rust", "--json"]
    status, listed = output(pins)
    unread: list[Exception] = []
    if status != 0:
        unread.append(
            findings.RefusedError(f"{' '.join(pins)} exited {status}", status=status)
        )
    try:
        roots = rust_workspaces.resolved()
    except ExceptionGroup as unplaced:
        raise ExceptionGroup(
            "the roots could not be named", [unplaced, *unread]
        ) from None
    if unread:
        raise ExceptionGroup("the pins could not be read", unread)
    return every_root(roots, listed)


def main(argv: list[str]) -> int:
    """Hold every declared minimum to the toolchain it names.

    Returns:
        The task's status: 0 when skipped or every group compiled.

    """
    argparse.ArgumentParser(
        prog="belt msrv-lint",
        description="Hold every declared minimum to the toolchain it names",
    ).parse_args(argv)
    if not selections.selected("cargo-manifests"):
        return skipped("no Cargo.toml tracked")
    # Before mise is asked for the pins: a repository that pins no Rust, or
    # a machine with no mise, is one refusal.
    pinned.toolchain("cargo")
    status, checked = verified()
    if status != 0:
        return status
    # Both directions printed, the lint:rust precedent: a run that
    # verified nothing must not read like a run that verified everything.
    if checked == 0:
        say("no member publishes: no minimum is promised, nothing compiled")
        return 0
    say(f"{checked} declared minimum(s) compiled at the toolchain they name")
    return 0
