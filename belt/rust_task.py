"""What the helpers of the belt's Rust tasks share (#1911).

lint:msrv's body (belt/msrv_lint.py) and lint:rust's and fix:rust's
(belt/rust_lint.py) run the same steps around their own: the belt and
its Python for its other helpers, a command with this process's
streams or read, the gate's features and compile surface, the installed
components, and the pgrx derivation and provisioning. Written once
here, so the helpers cannot drift apart on any of them. The tree's workspaces are
belt/rust_workspaces.py's `resolved()` (#2004, #2011), and the clippy
ladder is belt/clippy_ladder.py's.

The pgrx steps are belt/pgrx_env.py's, called in process (#2191).

Imported, never run; stdlib only.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import cargo_workspace, gate_surface, pgrx_env, pgrx_postgres
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from belt.gate_surface import Crate

POSTGRES = "aqua:theseus-rs/postgresql-binaries"
PIN = 'rust = { version = "1.xx.x", components = "clippy,rustfmt,llvm-tools" }'
NO_CARGO = "Cargo.toml present but cargo missing — pin rust in mise.toml"


def belt() -> Path:
    """Name the belt the task runs from.

    ORG_BELT_DIR, which the belt's [env] sets for every task and the
    bodies read; the package's own tree is the belt's real directory,
    never a planted one.

    Returns:
        The belt directory; the package's tree's `mise/` where
        ORG_BELT_DIR is unset or empty.

    """
    return Path(os.environ.get("ORG_BELT_DIR") or MISE)


def run(argv: Sequence[str], env: Mapping[str, str] | None = None) -> int:
    """Run a command with this process's streams.

    Returns:
        Its exit status.

    """
    return subprocess.run(argv, env=env).returncode


def output(argv: Sequence[str]) -> tuple[int, bytes]:
    """Run a command, reading what it prints; its stderr is this process's.

    What it prints is a document for belt/decoded.py's loaders, so it is
    handed on as the bytes it came as (#2478).

    Returns:
        Its exit status and its standard output.

    """
    done = subprocess.run(argv, stdout=subprocess.PIPE)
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

    Returns:
        The status, and the SDK correction for the compiles after it.

    """
    spelled = ",".join(str(major) for major in majors)
    try:
        prepared = pgrx_env.check(spelled, os.environ)
    except pgrx_env.RefusedError:
        return 1, {}
    listed, installed = output([
        "mise",
        "ls",
        POSTGRES,
        "--json",
    ])
    if pgrx_postgres.resolved(spelled, installed) is None:
        return 1, prepared
    return listed, prepared


def at_major(
    major: str | None, argv: Sequence[str], prepared: Mapping[str, str]
) -> int:
    """Run one compile with its own major's headers and Postgres.

    The variables are this command's alone, so the next major starts
    from the caller's environment (#1774, #1940). No major runs the
    command as it is.

    Returns:
        The command's status; 1 when the major could not be provisioned.

    """
    env = {**os.environ, **prepared}
    if major is not None:
        try:
            env |= pgrx_env.major_env(major, env)
        except pgrx_env.RefusedError:
            return 1
    return run(argv, env)


def installed_components(toolchain: str | None = None) -> list[str]:
    """List the rustup components a toolchain installed.

    None: the repository's own pin; else the toolchain named (the
    declared nightly, say).

    Returns:
        One line per component; none when rustup is absent or fails.

    """
    named = [] if toolchain is None else ["--toolchain", toolchain]
    try:
        done = subprocess.run(
            ["rustup", "component", "list", "--installed", *named],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except FileNotFoundError:
        return []
    return done.stdout.splitlines() if done.returncode == 0 else []


def has(components: list[str], name: str) -> bool:
    """Say whether a component is installed, as `grep -q "^<name>"` does.

    Returns:
        True when a line starts with the name.

    """
    return any(line.startswith(name) for line in components)


def held() -> set[str]:
    """Take the crates CLIPPY_EXCLUDE holds out of the gate.

    Returns:
        Its words.

    """
    return set(os.environ.get("CLIPPY_EXCLUDE", "").split())


def surface(cargo: str, where: Sequence[str] = ()) -> list[Crate]:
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
    return gate_surface.surface(cargo_workspace.workspace(cargo, where), held())
