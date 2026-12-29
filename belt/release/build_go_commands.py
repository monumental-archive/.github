"""Build every command of a Go module into staged/, with its licence texts.

The go-binary class's build step (#1384 moved it here from the
workflow's shell, refusals unchanged). Run from the module root on the
leg's own hardware, the toolchain on PATH and the build environment
(CGO_ENABLED and the rest) inherited from the job.

The command list comes from the module's own package graph, never from
a directory convention: a main package is what `go list` says is a
main package, wherever it lives. Each builds to staged/<last path
element>. Two refusals: a module with no main package is the wrong
class, and two main packages ending in the same element would build
one binary name, the second over the first.

Beside the binaries, staged/ gets the licence texts the archive owes for
the leg's target (belt/release/notices.py, #3447), whose refusals are its
own.

Exit status: 0 built, 1 refused, else go's own failing status.
"""

import argparse
import subprocess
from pathlib import Path

from belt import decoded, findings, pinned
from belt.release import notices, notices_go

MAINS = '{{if eq .Name "main"}}{{.ImportPath}}{{end}}'
STAGED = Path("staged")


def build() -> list[str]:
    """List the main packages and build each.

    Returns:
        The packages built.

    Raises:
        findings.RefusedError: no main package, or two building one name.

    """
    STAGED.mkdir(exist_ok=True)
    listed = subprocess.run(
        [pinned.toolchain("go"), "list", "-f", MAINS, "./..."],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    pkgs = [p for p in decoded.lines(listed) if p]
    if not pkgs:
        raise findings.RefusedError(
            "no main packages in this module — go-binary is the wrong class",
            annotate=True,
        )
    for p in pkgs:
        b = p.rpartition("/")[2]
        if (STAGED / b).exists():
            raise findings.RefusedError(
                f"two main packages both build a binary named {b}", annotate=True
            )
        subprocess.run(
            [pinned.toolchain("go"), "build", "-o", str(STAGED / b), p], check=True
        )
    return pkgs


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    target: str


def main(argv: list[str]) -> int:
    """Run the step.

    Returns:
        The exit status: 0 built, 1 refused, else go's.

    """
    parser = argparse.ArgumentParser(
        prog="belt build-go-commands", description="Run the step"
    )
    parser.add_argument("target", help="the leg's, as <goos>-<goarch>")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    try:
        shipment = notices.Shipment(build(), args.target)
        notices.fill(notices_go.go, shipment, STAGED)
    except subprocess.CalledProcessError as e:
        return e.returncode
    return 0
