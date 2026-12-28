"""cargo's account of the workspace, read once for the whole belt (#2455).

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
own: belt/release/notices_rust.py asks for a target's dependency graph.

Two reads ask a different question on purpose and are not this one:
belt/msrv_lint.py's (the dependency graph, no `--no-deps`) and
belt/fuzz_corpus.py's (whether the lockfile is fresh).

Imported, never run; stdlib only.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from belt import decoded, findings, pinned

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


NOT_AN_OBJECT = "cargo metadata is not a JSON object"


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
        findings.RefusedError: cargo failed (its status, its own words
            on stderr above), or printed what is not JSON or not an
            object (1): either names no workspace, and must never read
            as one with no crates (#1555).

    """
    argv = [cargo or pinned.toolchain("cargo"), "metadata", *asked]
    done = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(argv)} exited {done.returncode}", status=done.returncode
        )
    try:
        document = decoded.load_json(done.stdout)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            "cargo metadata did not give JSON", [str(bad)]
        ) from bad
    if not decoded.is_object(document):
        raise findings.RefusedError(NOT_AN_OBJECT)
    return document
