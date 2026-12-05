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

Two reads ask a different question on purpose and are not this one:
belt/msrv_lint.py's (the dependency graph, no `--no-deps`) and
belt/fuzz_corpus.py's (whether the lockfile is fresh).

Imported, never run; stdlib only.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from belt import decoded, findings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


NOT_AN_OBJECT = "cargo metadata is not a JSON object"


class WorkspaceError(Exception):
    """cargo's account of the workspace could not be read.

    `status` is cargo's own when cargo failed, else 1 after the finding
    that says what cargo printed instead of its account.
    """

    def __init__(self, status: int) -> None:
        """Carry the status the caller exits with."""
        super().__init__(status)
        self.status = status


def workspace(
    cargo: str,
    where: Sequence[str] = (),
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Read cargo's account of the workspace.

    The workspace's own packages, from the lockfile as it is: `where`
    is cargo's `--manifest-path` naming the workspace; empty, cargo
    finds the one at `cwd`. cargo's stderr is this process's.

    Returns:
        The decoded document, a JSON object as cargo prints it.

    Raises:
        WorkspaceError: cargo failed (its status), or printed what is
            not JSON or not an object (1, after the finding that says
            so): either names no workspace, and must never read as one
            with no crates (#1555).

    """
    done = subprocess.run(
        [cargo, "metadata", "--no-deps", "--format-version", "1", "--locked", *where],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
    )
    if done.returncode != 0:
        raise WorkspaceError(done.returncode)
    try:
        document = decoded.load_json(done.stdout)
    except decoded.UndecodableError as bad:
        findings.finding("", "cargo metadata did not give JSON", [str(bad)])
        raise WorkspaceError(1) from bad
    if not decoded.is_object(document):
        findings.finding("", NOT_AN_OBJECT)
        raise WorkspaceError(1)
    return document
