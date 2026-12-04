"""Refuse a built binary whose stamp is not the released commit.

The go-binary class's stamp check (#1371 moved it here from the
workflow's shell, refusals unchanged). Go embeds the module list and the
VCS facts in every binary, and `go version -m -json` reads them back
out of the built bytes — the artifact-carries-its-inventory property
this class rests on (stele#7) — decoded by belt/go_toolchain.py, the
one reader of a binary's build information (#2332), so a setting is
read by its key and never matched in another's value (#1556).
Asserted, not hoped: the stamped revision must equal the commit being
released and the tree must be clean, which binds the bytes to the
commit more strongly than any manifest-version comparison could; and
the bytes must carry a module stamp, or they carry no inventory at all.

Run from the module root after the build step, the caller's pinned go
on PATH: every file in staged/ is checked against `git rev-parse HEAD`.
A build leg carries no belt, so this is stdlib Python run from the canon
tree the leg recorded.

Exit status: 0 every stamp holds, 1 refused, else go's or git's own.
"""

import argparse
import subprocess
from pathlib import Path

from belt import findings, go_toolchain, typed_std


class RefusedError(Exception):
    """A binary is refused; the message says why."""


class ToolFailedError(Exception):
    """go or git failed; its own output already said why."""

    def __init__(self, status: int) -> None:
        """Keep the tool's exit status, which the step exits with."""
        super().__init__(status)
        self.status = status


def finished(done: subprocess.CompletedProcess[str]) -> str:
    """Pass a tool's output on, or its failure.

    Returns:
        Its standard output.

    Raises:
        ToolFailedError: the tool exited non-zero.

    """
    if done.returncode != 0:
        raise ToolFailedError(done.returncode)
    return done.stdout


def git(*args: str) -> str:
    """Run the runner's git.

    Returns:
        Its standard output.

    """
    return finished(
        subprocess.run(
            [typed_std.on_path("git"), *args],
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
    )


def check(binary: Path, head: str) -> None:
    """Hold one binary's stamp to the released commit.

    Raises:
        RefusedError: no build information, another revision or none, a
            modified tree, or no module stamp.
        ToolFailedError: go could not read the binary.

    """
    name = binary.name
    try:
        info = go_toolchain.build_info(typed_std.on_path("go"), str(binary))
    except go_toolchain.NoBuildInfoError as e:
        if e.status:
            raise ToolFailedError(e.status) from None
        msg = f"{name}: carries no Go build information"
        raise RefusedError(msg) from None
    rev = info.settings.get("vcs.revision", "")
    modified = info.settings.get("vcs.modified", "")
    if rev != head:
        stamped = rev or "<none>"
        msg = f"{name}: stamped revision {stamped} is not the released commit {head}"
        raise RefusedError(msg)
    if modified != "false":
        state = modified or "<none>"
        msg = f"{name}: vcs.modified={state} — a release builds a clean tree"
        raise RefusedError(msg)
    if not info.main:
        msg = f"{name}: no module stamp — the shipped bytes must carry their inventory"
        raise RefusedError(msg)


def check_staged() -> None:
    """Hold every staged binary, in name order, to the released commit.

    Raises:
        RefusedError: nothing staged, or a binary refused.

    """
    head = git("rev-parse", "HEAD").strip()
    binaries = sorted(p for p in Path("staged").glob("*") if p.is_file())
    if not binaries:
        msg = "staged/ holds no binary — nothing was built to check"
        raise RefusedError(msg)
    for b in binaries:
        check(b, head)


def main(argv: list[str]) -> int:
    """Run the step.

    Returns:
        The exit status: 0 every stamp holds, 1 refused, else the tool's.

    """
    argparse.ArgumentParser(
        prog="belt check-go-stamps", description="Run the step"
    ).parse_args(argv)
    try:
        check_staged()
    except RefusedError as e:
        findings.finding("", str(e), annotate=True)
        return 1
    except ToolFailedError as e:
        return e.status
    return 0
