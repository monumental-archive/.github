"""What the helpers of the belt's Rust tasks share (#1911).

lint:msrv's body (belt/msrv_lint.py) and lint:rust's and fix:rust's
(belt/rust_lint.py) run the same steps around their own: a command
with this process's streams or read, the gate's features and compile
surface, the environment a crate is compiled in, the installed
components, and the pgrx derivation and provisioning. The Rust mutation
leg compiles each crate as they do (#3360). Written once here, so the
helpers cannot drift apart on any of them. So is the form a Rust pin is
written in, for every remedy that shows one (#2982). The tree's
workspaces are belt/rust_workspaces.py's `resolved()` (#2004, #2011), and
the clippy ladder is belt/clippy_ladder.py's.

The pgrx steps are belt/pgrx_env.py's, called in process (#2191).

Imported, never run; stdlib only.
"""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

from belt import (
    cargo_workspace,
    decoded,
    findings,
    gate_surface,
    pgrx_env,
    pgrx_postgres,
    pinned,
    rust_workspaces,
    tool_run,
)
from belt.cargo_env import NO_DEBUG

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from belt.gate_surface import Crate

POSTGRES = "aqua:theseus-rs/postgresql-binaries"


def toolchain_pin(version: str, components: str = "") -> str:
    """Write one toolchain's entry in the `rust` pin, as lint:rust holds it.

    The profile is named so that the pin, not the machine, decides what
    is installed: rustup's default adds the html docs, which no task
    reads and every gate row would unpack (#2982).

    Returns:
        The inline table.

    """
    named = f', components = "{components}"' if components else ""
    return f'{{ version = "{version}", profile = "minimal"{named} }}'


def nightly_pin(version: str) -> str:
    """Write the dated nightly's entry: what fuzzing and branch coverage need.

    Returns:
        The inline table.

    """
    return toolchain_pin(version, "rust-src,llvm-tools")


STABLE = toolchain_pin("1.xx.x", "clippy,rustfmt,llvm-tools")
PIN = f"rust = {STABLE}"


def both_pins(nightly: str) -> list[str]:
    """Write the pin of a repository that declares the nightly beside stable.

    Returns:
        The pin's lines.

    """
    return ["rust = [", f"  {STABLE},", f"  {nightly_pin(nightly)},", "]"]


def run(argv: Sequence[str], env: Mapping[str, str] | None = None) -> int:
    """Run a command with this process's streams.

    One that cannot be started is belt/tool_run.py's refusal.

    Returns:
        Its exit status.

    """
    try:
        return subprocess.run(argv, env=env).returncode
    except OSError as err:
        tool_run.unstarted(err, argv[0])


def output(argv: Sequence[str]) -> tuple[int, bytes]:
    """Run a command, reading what it prints; its stderr is this process's.

    What it prints is a document for belt/decoded.py's loaders, so it is
    handed on as the bytes it came as (#2478). One that cannot be started
    is belt/tool_run.py's refusal.

    Returns:
        Its exit status and its standard output.

    """
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE)
    except OSError as err:
        tool_run.unstarted(err, argv[0])
    return done.returncode, done.stdout


def features() -> list[str]:
    """Take the features every crate is compiled with.

    CLIPPY_FEATURES lets a repo whose features are mutually exclusive
    say so; everything else gets --all-features, because an unlinted
    feature is unlinted code. The compile surface is the gate's, stated
    once: lint:msrv reads the same variable rather than a twin.

    Returns:
        The flag words, split as bash splits an unquoted value.

    """
    return (os.environ.get("CLIPPY_FEATURES") or "--all-features").split()


def built_as(crate: Crate) -> dict[str, str]:
    """Take the environment one crate is compiled in.

    Returns:
        This process's, with cargo-fuzz's flags for a harness (#2093)
        and no debugging information (#3399).

    """
    flags = rust_workspaces.rustflags(os.environ, harness=crate.harness)
    return os.environ | flags | NO_DEBUG


def pgrx_pairs(crates: Sequence[Crate]) -> tuple[list[tuple[Crate, int]], list[int]]:
    """Take each extension at its major, and the majors to register (#1795).

    From the belt's one derivation, belt/pgrx_env.py: every task builds
    each extension at its highest major.

    Returns:
        `(crate, major)` per extension, and the majors, ascending.

    """
    highest = pgrx_env.highest(crates)
    return highest, pgrx_env.union(highest)


def register(majors: Sequence[int]) -> tuple[int, dict[str, str]]:
    """Ready this machine to build the extensions, before anything compiles.

    The SDK, and the ICU headers and Postgres pin of every major the
    pass builds, checked first (#1774, #1940).

    A refusal is written here and the caller goes on (#2675).

    Returns:
        The status, and the SDK correction for the compiles after it.

    """
    spelled = ",".join(str(major) for major in majors)
    try:
        prepared = pgrx_env.check(spelled, os.environ)
        listed, installed = output([
            "mise",
            "ls",
            POSTGRES,
            "--json",
        ])
        pgrx_postgres.resolved(spelled, installed)
    except findings.RefusedError as refused:
        refused.write()
        return 1, {}
    return listed, prepared


def at_major(
    major: str | None, argv: Sequence[str], prepared: Mapping[str, str]
) -> int:
    """Run one compile with its own major's headers and Postgres.

    The variables are this command's alone, so the next major starts
    from the caller's environment (#1774, #1940). No major adds none of
    them. Every compile makes no debugging information (#3399).

    Returns:
        The command's status; 1 when the major could not be provisioned.

    """
    env = {**os.environ, **prepared, **NO_DEBUG}
    if major is not None:
        try:
            env |= pgrx_env.major_env(major, env)
        except findings.RefusedError as refused:
            refused.write()
            return 1
    return run(argv, env)


def installed_components(toolchain: str | None = None) -> list[str]:
    """List the rustup components a toolchain installed.

    None: the repository's own pin; else the toolchain named (the
    declared nightly, say).

    Returns:
        One line per component; none when rustup fails, or is not
        pinned, which a task's own cargo is refused for.

    Raises:
        findings.RefusedError: rustup printed what is not text.

    """
    named = [] if toolchain is None else ["--toolchain", toolchain]
    try:
        rustup = pinned.toolchain("rustup")
    except findings.RefusedError:
        return []
    done = subprocess.run(
        [rustup, "component", "list", "--installed", *named],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if done.returncode != 0:
        return []
    try:
        return decoded.lines(decoded.load_text(done.stdout))
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            "`rustup component list` did not print text", [str(bad)]
        ) from bad


def has(components: list[str], name: str) -> bool:
    """Say whether a component is installed, as `grep -q "^<name>"` does.

    Returns:
        True when a line starts with the name.

    """
    return any(line.startswith(name) for line in components)


def surface(where: Sequence[str] = ()) -> list[Crate]:
    """Derive the workspace's compile surface, the belt's one derivation (#813).

    gate_surface.py reads cargo's own account — `workspace_members`, not
    `workspace_default_members` — and classifies each member, so
    lint:rust, fix:rust, lint:pg-clippy, test:pgrx and lint:msrv cannot
    disagree about which crates exist or what kind each one is. `where`
    is cargo's `--manifest-path` naming the workspace; empty, cargo
    finds the one at the working directory. A read that fails ends the
    command at the launcher (#2444).

    Returns:
        The crates.

    """
    return gate_surface.surface(cargo_workspace.workspace(where))
