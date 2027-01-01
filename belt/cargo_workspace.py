"""cargo's account of the workspace and of what it builds, read here (#2455).

Every helper that asks cargo for the workspace's own packages, from the
lockfile, calls `workspace`: the command line, the decode and the two
ways the read fails are written here and nowhere else, so a change to
how the belt reads the workspace (a flag, the format version,
`--locked`) is one change. `--locked` beside `--no-deps` changes
nothing on cargo 1.97.1, which resolves nothing then and neither reads
nor writes the lock; it states that the lockfile is read as it is.

Its own module, not belt/rust_task.py's: rust_task imports
belt/pgrx_env.py, which reads the workspace too.

`metadata` is the read under it, for a caller with a question of its
own: belt/release/notices_rust.py asks for every crate a target needs.

WHICH CRATES ARE BUILT is `tree`'s answer, and `built` takes them out of
`metadata`'s packages (#3974). The graph `cargo metadata` prints under
`resolve` is the one cargo locks. It keeps an optional dependency that is
off where a feature that is on names it weakly (`dep?/feature`), and cargo
decides which crates it builds afterwards. `cargo tree` prints that
decision and `cargo metadata` does not (cargo 1.97.1 and 1.100.1).

Two reads ask a different question on purpose and are not this one:
belt/msrv_lint.py's (the dependency graph, no `--no-deps`) and
belt/fuzz_corpus.py's (whether the lockfile is fresh).

Imported, never run; stdlib only.
"""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from typing import TYPE_CHECKING, Protocol

from belt import decoded, findings, pinned, typed_std

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


NOT_AN_OBJECT = "cargo metadata is not a JSON object"
# A crate as `cargo tree` prints it: its name and version, then `(proc-macro)`
# and the source of one that is not from crates.io, where it has them.
CRATE = re.compile(r"(\S+) v([0-9]\S*)(?: \(.+\))?")
# The end of a crate's line where its own dependencies are printed above.
REPEATED = " (*)"


class Named(Protocol):
    """A package by what both of cargo's answers say of it."""

    @property
    def name(self) -> str:
        """Its name."""
        ...

    @property
    def version(self) -> str:
        """Its version."""
        ...


def workspace(
    where: Sequence[str] = (),
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    cargo: str | None = None,
) -> dict[str, object]:
    """Read cargo's account of the workspace.

    The workspace's own packages, from the lockfile as it is: `where`
    is cargo's `--manifest-path` naming the workspace; empty, cargo
    finds the one at `cwd`. cargo's stderr is this process's. A cargo
    that cannot say is `metadata`'s refusal.

    Returns:
        The decoded document, a JSON object as cargo prints it.

    """
    asked = ("--no-deps", "--format-version", "1", "--locked", *where)
    return metadata(asked, cwd=cwd, env=env, cargo=cargo)


def metadata(
    asked: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    cargo: str | None = None,
) -> dict[str, object]:
    """Run `cargo metadata` with these arguments and decode its answer.

    `cargo` is the one a caller found by a pin of its own; None, the one
    the repository's config pins.

    Returns:
        The decoded document, a JSON object as cargo prints it.

    Raises:
        findings.RefusedError: cargo printed what is not JSON or not an
            object: it names no workspace, and must never read as one
            with no crates (#1555). A cargo that failed is `printed`'s.

    """
    argv = [cargo or pinned.toolchain("cargo"), "metadata", *asked]
    try:
        document = decoded.load_json(printed(argv, cwd=cwd, env=env))
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            "cargo metadata did not give JSON", [str(bad)]
        ) from bad
    if not decoded.is_object(document):
        raise findings.RefusedError(NOT_AN_OBJECT)
    return document


def printed(
    argv: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> bytes:
    """Run a cargo command for what it prints.

    Returns:
        Its stdout.

    Raises:
        findings.RefusedError: cargo failed: its status, its own words on
            stderr above.

    """
    done = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(argv)} exited {done.returncode}", status=done.returncode
        )
    return done.stdout


def tree(
    packages: Sequence[str], edges: str, target: str, asked: Sequence[str] = ()
) -> Counter[tuple[str, str]]:
    """Ask cargo which crates it builds for these packages, themselves included.

    `edges` is the kinds of dependency followed, as `-e` takes them, and
    `target` a triple or `all`. `asked` is any other argument: the
    features, or the workspace's manifest. No package builds no crate, and
    cargo is not asked: with none named it answers for the workspace's own.

    Returns:
        Each name and version printed, and how many crates are of it. Two
        from two sources are told apart by the source cargo prints, which
        it shortens for a reader, so they are counted and never named.

    Raises:
        findings.RefusedError: what cargo printed is not text, or has a line
            that is no crate. A cargo that failed is `printed`'s.

    """
    if not packages:
        return Counter()
    argv = [
        pinned.toolchain("cargo"),
        "tree",
        "--locked",
        *("-e", edges),
        *("--target", target),
        *("--prefix", "none"),
        *("--format", "{p}"),
        *(word for package in packages for word in ("-p", package)),
        *asked,
    ]
    try:
        text = decoded.load_text(printed(argv))
    except decoded.UndecodableError as bad:
        raise findings.RefusedError("cargo tree did not give text", [str(bad)]) from bad
    # A blank line stands between the trees of two packages.
    crates = dict.fromkeys(
        line.removesuffix(REPEATED) for line in decoded.lines(text) if line
    )
    found: Counter[tuple[str, str]] = Counter()
    for line in crates:
        crate = CRATE.fullmatch(line)
        if crate is None:
            raise findings.RefusedError(f"cargo tree printed no crate: {line}")
        found[typed_std.required(crate, 1), typed_std.required(crate, 2)] += 1
    return found


def built[P: Named](packages: Sequence[P], listed: Counter[tuple[str, str]]) -> list[P]:
    """Take the packages of `cargo metadata` that `tree` listed.

    The two answers share a name and a version, and no id.

    Returns:
        Those built, in cargo's order.

    Raises:
        findings.RefusedError: some of the packages of one name and version
            are built and some are not, which cargo does not tell apart.

    """
    held = Counter((package.name, package.version) for package in packages)
    for (name, version), crates in held.items():
        if listed[name, version] not in {0, crates}:
            raise findings.RefusedError(
                f"cargo does not tell which {name}@{version} is built: the lock"
                f" holds {crates}, and cargo tree lists {listed[name, version]}"
            )
    return [package for package in packages if listed[package.name, package.version]]
