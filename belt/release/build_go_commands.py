"""Build every command of a Go module into staged/.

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

Exit status: 0 built, 1 refused, else go's own failing status.
"""

import argparse
import subprocess
from pathlib import Path

from belt import findings

MAINS = '{{if eq .Name "main"}}{{.ImportPath}}{{end}}'


class RefusedError(Exception):
    """The build is refused; the message says why."""


def build() -> None:
    """List the main packages and build each.

    Raises:
        RefusedError: no main package, or two building one name.

    """
    staged = Path("staged")
    staged.mkdir(exist_ok=True)
    listed = subprocess.run(
        ["go", "list", "-f", MAINS, "./..."],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    pkgs = [p for p in listed.splitlines() if p]
    if not pkgs:
        msg = "no main packages in this module — go-binary is the wrong class"
        raise RefusedError(msg)
    for p in pkgs:
        b = p.rpartition("/")[2]
        if (staged / b).exists():
            msg = f"two main packages both build a binary named {b}"
            raise RefusedError(msg)
        subprocess.run(["go", "build", "-o", str(staged / b), p], check=True)


def main(argv: list[str]) -> int:
    """Run the step.

    Returns:
        The exit status: 0 built, 1 refused, else go's.

    """
    argparse.ArgumentParser(
        prog="belt build-go-commands", description="Run the step"
    ).parse_args(argv)
    try:
        build()
    except RefusedError as e:
        findings.finding("", str(e), annotate=True)
        return 1
    except subprocess.CalledProcessError as e:
        return e.returncode
    return 0
