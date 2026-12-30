"""Build every command of a Go module into staged/, with its licence texts.

The go-binary class's build step (#1384 moved it here from the
workflow's shell, refusals unchanged). Run from the module root on the
leg's own hardware, the toolchain on PATH and the build environment
(CGO_ENABLED and the rest) inherited from the job.

The command list comes from the module's own package graph, never from
a directory convention: a main package is what `go list` says is a
main package on the leg's target, wherever it lives. Each builds to staged/<last path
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
from typing import TYPE_CHECKING

from belt import decoded, findings, pinned
from belt.release import notices, notices_go

if TYPE_CHECKING:
    from collections.abc import Iterable

MAINS = '{{if eq .Name "main"}}{{.ImportPath}}{{end}}'
STAGED = Path("staged")


def commands(target: str) -> list[str]:
    """List the module's main packages, as go sees them on a target.

    A target that names no platform is `notices_go.platform`'s refusal.

    Returns:
        Their import paths, in go's order.

    Raises:
        findings.RefusedError: there is none.

    """
    listed = notices_go.answer(
        "list", "-f", MAINS, "./...", **notices_go.platform(target)
    )
    found = [p for p in decoded.lines(listed) if p]
    if not found:
        raise findings.RefusedError(
            "no main packages in this module — go-binary is the wrong class",
            annotate=True,
        )
    return found


def shipments(targets: Iterable[str]) -> list[notices.Shipment]:
    """Say what the module's archive compiles in, for each target.

    Returns:
        A shipment for each target, of the commands it has there.

    """
    return [notices.Shipment(commands(target), target) for target in targets]


def build(packages: list[str]) -> None:
    """Build each main package into the stage.

    Raises:
        findings.RefusedError: two build one name.

    """
    STAGED.mkdir(exist_ok=True)
    for p in packages:
        b = p.rpartition("/")[2]
        if (STAGED / b).exists():
            raise findings.RefusedError(
                f"two main packages both build a binary named {b}", annotate=True
            )
        subprocess.run(
            [pinned.toolchain("go"), "build", "-o", str(STAGED / b), p], check=True
        )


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
        (shipment,) = shipments([args.target])
        build(shipment.packages)
        notices.fill(notices_go.go, shipment, STAGED)
    except subprocess.CalledProcessError as e:
        return e.returncode
    return 0
