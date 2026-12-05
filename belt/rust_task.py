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

import contextlib
import io
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import cargo_workspace, findings, gate_surface, pgrx_env, pgrx_postgres
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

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


def name_of(spec: str) -> str:
    """Take a package spec's name, as bash's `${spec%@*}` does.

    Returns:
        The text before the last `@`; the whole spec when it has none.

    """
    head, at, _ = spec.rpartition("@")
    return head if at else spec


def run(argv: Sequence[str], env: Mapping[str, str] | None = None) -> int:
    """Run a command with this process's streams.

    Returns:
        Its exit status.

    """
    return subprocess.run(argv, env=env, check=False).returncode


def output(argv: Sequence[str], stdin: str = "") -> tuple[int, str]:
    """Run a command, reading what it prints; its stderr is this process's.

    Returns:
        Its exit status and its standard output.

    """
    done = subprocess.run(
        argv, input=stdin, stdout=subprocess.PIPE, text=True, check=False
    )
    return done.returncode, done.stdout


def call(
    command: Callable[[list[str]], int], argv: list[str], stdin: str = ""
) -> tuple[int, str]:
    """Call a belt command's `main` in this process, reading what it prints.

    A belt helper never starts another as a process (#2177): the call is
    this process's, so coverage and mutation see it. `stdin` is what the
    command reads, its stderr is this process's, and a `SystemExit` (an
    argparse usage error) is its status.

    Returns:
        Its status and its standard output.

    """
    out = io.StringIO()
    saved = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out):
            try:
                status = command(argv)
            except SystemExit as exc:
                status = exc.code if isinstance(exc.code, int) else 1
    finally:
        sys.stdin = saved
    return status, out.getvalue()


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


def pgrx_pairs(crates: Sequence[Crate]) -> tuple[list[list[str]], str]:
    """Take each extension's major, and the majors to register (#1795).

    From the belt's one derivation, belt/pgrx_env.py: every task builds
    each extension at its highest major.

    Returns:
        `[spec, major]` per extension, and the majors.

    """
    highest = pgrx_env.highest(crates)
    pairs = [[spec, str(major)] for spec, major in highest]
    return pairs, pgrx_env.union(highest)


def register(majors: str) -> tuple[int, dict[str, str]]:
    """Ready this machine to build the extensions, before anything compiles.

    The SDK, and the ICU headers and Postgres pin of every major the
    pass builds, checked first (#1774, #1940).

    Returns:
        The status, and the SDK correction for the compiles after it.

    """
    try:
        prepared = pgrx_env.check(majors, os.environ)
    except pgrx_env.RefusedError:
        return 1, {}
    listed, installed = output([
        shutil.which("mise") or "mise",
        "ls",
        POSTGRES,
        "--json",
    ])
    checked, _ = call(pgrx_postgres.main, ["--majors", majors], installed)
    return checked or listed, prepared


def at_major(major: str, argv: Sequence[str], prepared: Mapping[str, str]) -> int:
    """Run one compile with its own major's headers and Postgres.

    The variables are this command's alone, so the next major starts
    from the caller's environment (#1774, #1940). An empty major runs
    the command as it is.

    Returns:
        The command's status; 1 when the major could not be provisioned.

    """
    env = {**os.environ, **prepared}
    if major:
        try:
            env |= pgrx_env.major_env(major, env)
        except pgrx_env.RefusedError:
            return 1
    return run(argv, env)


def installed_components(toolchain: str = "") -> list[str]:
    """List the rustup components a toolchain installed.

    Empty: the repository's own pin; else the toolchain named (the
    declared nightly, say).

    Returns:
        One line per component; none when rustup is absent or fails.

    """
    rustup = shutil.which("rustup")
    if rustup is None:
        return []
    named: list[str] = ["--toolchain", toolchain] if toolchain else []
    done = subprocess.run(
        [rustup, "component", "list", "--installed", *named],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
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


def surface(cargo: str, where: Sequence[str] = ()) -> tuple[int, list[Crate]]:
    """Derive the workspace's compile surface, the belt's one derivation (#813).

    gate_surface.py reads cargo's own account — `workspace_members`, not
    `workspace_default_members` — and classifies each member, so
    lint:rust, fix:rust, lint:pg-clippy, test:pgrx and lint:msrv cannot
    disagree about which crates exist or what kind each one is. `where`
    is cargo's `--manifest-path` naming the workspace; empty, cargo
    finds the one at the working directory.

    Returns:
        The status (cargo's, or 1 after the finding when the document
        names no workspace) and the crates; none on a failure.

    """
    try:
        document = cargo_workspace.workspace(cargo, where)
    except cargo_workspace.WorkspaceError as failed:
        return failed.status, []
    try:
        return 0, gate_surface.surface(document, held())
    except gate_surface.NotAWorkspaceError as bad:
        findings.finding("", str(bad))
        return 1, []
