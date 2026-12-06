"""The body of lint:msrv, run by its task (#1911).

Usage:
  belt msrv-lint

The task keeps its guard (a tracked Cargo.toml), the call, and its skip
message; everything after the guard is here, so it comes under the
coverage and mutation legs (CONTRIBUTING, "A helper's language").
Behaviour, messages and exit statuses are the body's own, unchanged.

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
closing count covers every root. A cargo-fuzz root is compiled with `--cfg fuzzing`, as
cargo-fuzz builds it (#2093).

Run in the repository's root, with cargo, mise and the belt on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import shutil
from typing import TYPE_CHECKING

from belt import (
    cargo_workspace,
    decoded,
    findings,
    gate_surface,
    msrv_plan,
    rust_task,
    rust_workspaces,
)
from belt.rust_task import NO_CARGO, belt, features, output, run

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
    #1940); the rest compile with the gate's own features. A red
    compile is at the DERIVED number, which the plan has already held
    each promise to, so msrv_plan.py says what that means (#1850) and
    the remedy never reads as "raise the promise"; the status stays
    cargo's own.

    Returns:
        cargo's status.

    """
    if each.major is None:
        own, major = features(), ""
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
        major, argv, {**prepared, "RUSTUP_TOOLCHAIN": each.toolchain}
    )
    if status != 0:
        msrv_plan.compile_failed(root, each.toolchain, each.specs)
    return status


class RedError(Exception):
    """A step was red, with the task's status for it, its words already said."""

    def __init__(self, status: int) -> None:
        """Hold the status the task ends with."""
        super().__init__(status)
        self.status = status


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
        RedError: a step failed, with the first failure's status.

    """
    at = ["--manifest-path", root]
    status = run(["cargo", "fetch", "--locked", *at])
    if status != 0:
        raise RedError(status)
    graph = ["cargo", "metadata", "--format-version", "1", "--locked", *at]
    status, metadata = output([*graph, *features()])
    if status != 0:
        raise RedError(status)
    try:
        document = decoded.load_json(metadata.encode())
    except decoded.UndecodableError as bad:
        findings.finding("", "cargo metadata did not give JSON", [str(bad)])
        raise RedError(1) from bad
    if not decoded.is_object(document):
        findings.finding("", cargo_workspace.NOT_AN_OBJECT)
        raise RedError(1)
    held = rust_task.held()
    # belt/pgrx_env.py says, once, which major each extension is built at:
    # its highest, the same major lint:pg-clippy and fix:rust build it
    # at (#813, #1795). A pgrx crate cannot be compiled with
    # --all-features, so its own major rides the plan rather than this
    # task guessing.
    pairs, majors = rust_task.pgrx_pairs(gate_surface.surface(document, held))
    inputs = msrv_plan.Inputs(document, listing, belt() / "rust-floor.toml", root)
    try:
        return msrv_plan.checks(inputs, held, pairs), majors
    except msrv_plan.RefusedError as refused:
        raise RedError(1) from refused


def compile_plan(plan: msrv_plan.Plan, root: str, prepared: Mapping[str, str]) -> int:
    """Say each note, then compile each check, in the plan's order.

    Every group is compiled, an earlier red stopping none after it: no
    group reads another's result.

    Returns:
        How many groups were compiled.

    Raises:
        RedError: a compile was red, with the first red one's status.

    """
    for note in plan.notes:
        say(note)
    status = 0
    for each in plan.checks:
        red = check(each, root, prepared)
        status = status or red
    if status != 0:
        raise RedError(status)
    return len(plan.checks)


def workspace(root: str, listing: bytes) -> int:
    """Plan one workspace's declared minimums and compile each.

    `root` is the workspace's manifest, as rust_workspaces.py names it.

    Returns:
        How many groups were compiled.

    Raises:
        RedError: a step was red, with the first failure's status.

    """
    plan, majors = planned(root, listing)
    # Only when an extension is in the plan, so a repo without one pays
    # nothing.
    prepared: dict[str, str] = {}
    if any(each.major is not None for each in plan.checks):
        status, prepared = rust_task.register(majors)
        if status != 0:
            raise RedError(status)
    return compile_plan(plan, root, prepared)


def every_root(roots: Sequence[str], listing: bytes) -> int:
    """Run every workspace, an earlier red stopping none after it.

    Returns:
        How many groups were compiled across every root.

    Raises:
        RedError: a root was red, with the first red root's status.

    """
    status = 0
    checked = 0
    for root in roots:
        # A cargo-fuzz crate is compiled with `--cfg fuzzing`, as
        # cargo-fuzz builds it (#2093).
        try:
            with rust_workspaces.built_as(root):
                checked += workspace(root, listing)
        except RedError as red:
            status = status or red.status
    if status != 0:
        raise RedError(status)
    return checked


def verified() -> int:
    """Read the tree's workspaces and the pins once, then run every root.

    The roots and the pins are read whatever the other gave: neither
    reads the other, so a run missing both says both.

    Returns:
        How many groups were compiled.

    Raises:
        RedError: with mise's status when the pins could not be read,
            else 1 when the roots could not be named (said by
            rust_workspaces.py), else every_root's.

    """
    roots = rust_workspaces.resolved()
    # Read once, before any workspace: the pins are the machine's, not a
    # workspace's.
    status, listed = output(["mise", "ls", "rust", "--json"])
    if roots is None:
        raise RedError(status or 1)
    if status != 0:
        raise RedError(status)
    return every_root(roots, listed.encode())


def main(argv: list[str]) -> int:
    """Run the body after the task's guard.

    Returns:
        The task's status.

    """
    argparse.ArgumentParser(
        prog="belt msrv-lint", description="Run the body after the task's guard"
    ).parse_args(argv)
    # A repo with a Cargo.toml has rust pinned as a build input; cargo
    # absent is a broken toolchain, and skipping would be the
    # vacuous-success failure.
    red = shutil.which("cargo") is None
    if red:
        findings.finding("", NO_CARGO)
    # The pins this reads are mise's own account of them, so mise itself
    # is an input. It is always present inside a mise task; asserted
    # anyway, because the alternative to a red here is a check that
    # silently sees no pins and calls a repo unpinned. Neither tool
    # needs the other, so a run missing both says both, then is red once.
    if shutil.which("mise") is None:
        findings.finding("", NO_MISE)
        return 1
    if red:
        return 1
    try:
        checked = verified()
    except RedError as failed:
        return failed.status
    # Both directions printed, the lint:rust precedent: a run that
    # verified nothing must not read like a run that verified everything.
    if checked == 0:
        say("every declared minimum sits outside the gate's compile surface")
        say("nothing verified — the exclusions above are what to remove")
        return 0
    say(f"{checked} declared minimum(s) compiled at the toolchain they name")
    return 0
