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

from belt import findings, go_toolchain


def check(binary: Path, head: str) -> None:
    """Hold one binary's stamp to the released commit.

    Raises:
        findings.RefusedError: no build information, another revision or none, a
            modified tree, or no module stamp. A go that could not read
            the binary is go_toolchain's refusal, with go's status.

    """
    name = binary.name
    info = go_toolchain.build_info(str(binary))
    if info is None:
        raise findings.RefusedError(
            f"{name}: carries no Go build information", annotate=True
        )
    rev = info.settings.get("vcs.revision")
    modified = info.settings.get("vcs.modified")
    if rev != head:
        stamped = rev or "<none>"
        raise findings.RefusedError(
            f"{name}: stamped revision {stamped} is not the released commit {head}",
            annotate=True,
        )
    if modified != "false":
        state = modified or "<none>"
        raise findings.RefusedError(
            f"{name}: vcs.modified={state} — a release builds a clean tree",
            annotate=True,
        )
    if not info.main:
        raise findings.RefusedError(
            f"{name}: no module stamp — the shipped bytes must carry their inventory",
            annotate=True,
        )


def check_staged() -> None:
    """Hold every staged binary, in name order, to the released commit.

    Raises:
        findings.RefusedError: nothing staged, or a binary refused.

    """
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()
    binaries = sorted(p for p in Path("staged").glob("*") if p.is_file())
    if not binaries:
        raise findings.RefusedError(
            "staged/ holds no binary — nothing was built to check", annotate=True
        )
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
    except subprocess.CalledProcessError as e:
        return e.returncode
    return 0
