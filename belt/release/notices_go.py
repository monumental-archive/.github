"""Say what a Go artifact compiles in, for the licence texts it carries (#3447).

The Go half of belt/release/notices.py: `go`, handed to its `fill`, and
`owed`, the part of it the repository's tracked files decide.

What is compiled in is the toolchain's own answer: `go list -deps` for
the target, by module, from the commands shipped. The main module is the
repository's own, under its `LICENSES/`; each other one's files are
carried. The standard library's notices are the toolchain's.

Imported, never run; stdlib only.
"""

import os
import subprocess
from pathlib import Path

from belt import decoded, findings, pinned
from belt.release import notices

# One line per package `go list` names: its module's, or an empty one for
# a package of the standard library, which has none.
MODULE = (
    '{{with .Module}}{{.Main}}{{"\\t"}}{{.Path}}{{"\\t"}}{{.Version}}'
    '{{"\\t"}}{{.Dir}}{{end}}'
)


def answer(*arguments: str, **settings: str) -> str:
    """Ask the caller's own go, under these settings of its environment.

    One that fails raises, having said why on stderr.

    Returns:
        What it printed.

    """
    printed = subprocess.run(
        [pinned.toolchain("go"), *arguments],
        check=True,
        env=os.environ | settings,
        stdout=subprocess.PIPE,
    ).stdout
    return decoded.load_text(printed)


def platform(target: str) -> dict[str, str]:
    """Name a target to go as build-go-binary.yml builds for it.

    The class names a target `<goos>-<goarch>` and builds without cgo,
    which decides the files go reads, wherever go is asked.

    Returns:
        The settings of go's environment.

    Raises:
        findings.RefusedError: the target is not named so.

    """
    goos, _, goarch = target.partition("-")
    if not goos or not goarch:
        raise findings.RefusedError(f"{target!r} is not <goos>-<goarch>", annotate=True)
    return {"GOOS": goos, "GOARCH": goarch, "CGO_ENABLED": "0"}


def modules(shipment: notices.Shipment) -> list[notices.Package]:
    """List the modules compiled into the commands shipped.

    A target that names no platform is `platform`'s refusal. The main
    module is the repository's own code, under its own `LICENSES/`, and
    is left out.

    Returns:
        Each module once, in name order, at the version go.mod resolves.

    Raises:
        findings.RefusedError: go names no directory for a module, as of
            one in a `vendor/`, which holds the packages a build needs
            and not the module whole.

    """
    query = ["list", "-deps", "-f", MODULE, *shipment.packages]
    found: set[notices.Package] = set()
    # A directory is the last field, and any character but a newline may be
    # in its name.
    for line in answer(*query, **platform(shipment.target)).split("\n"):
        if line:
            main, name, version, source = line.split("\t", 3)
            if main == "true":
                continue
            if not source:
                raise findings.RefusedError(
                    f"go names no directory for {name}@{version}, whose licence"
                    " files are owed",
                    annotate=True,
                )
            found.add(notices.Package(name, version, Path(source)))
    return sorted(found)


def owed(shipment: notices.Shipment, directory: Path) -> None:
    """Write what the modules compiled into a Go artifact owe.

    A module declares no licence, so the artifact carries every text the
    canon holds.
    """
    notices.owe(modules(shipment), set(notices.held()), directory)


def go(shipment: notices.Shipment, directory: Path) -> None:
    """Write what a Go artifact owes: its modules' part, then the toolchain's."""
    owed(shipment, directory)
    root = Path(answer("env", "GOROOT").strip())
    notices.toolchain([root / "LICENSE", root / "PATENTS"], directory)
