"""Say what a Go artifact compiles in, for the licence texts it carries (#3447).

The Go half of belt/release/notices.py, `go`, handed to its `fill`.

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


def modules(shipment: notices.Shipment) -> list[notices.Package]:
    """List the modules compiled into the commands shipped.

    The target is named as the class names one, `<goos>-<goarch>`. The
    main module is the repository's own code, under its own `LICENSES/`,
    and is left out.

    Returns:
        Each module once, in name order, at the version go.mod resolves.

    Raises:
        findings.RefusedError: the target is not named so, or go names no
            directory for a module, as of one in a `vendor/`, which holds
            the packages a build needs and not the module whole.

    """
    goos, _, goarch = shipment.target.partition("-")
    if not goos or not goarch:
        raise findings.RefusedError(
            f"{shipment.target!r} is not <goos>-<goarch>", annotate=True
        )
    query = ["list", "-deps", "-f", MODULE, *shipment.packages]
    found: set[notices.Package] = set()
    # A directory is the last field, and any character but a newline may be
    # in its name.
    for line in answer(*query, GOOS=goos, GOARCH=goarch).split("\n"):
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


def go(shipment: notices.Shipment, directory: Path) -> None:
    """Write what a Go artifact owes.

    A module declares no licence, so the artifact carries every text the
    canon holds.
    """
    notices.carry(modules(shipment), directory)
    notices.full_texts(notices.held(), directory)
    root = Path(answer("env", "GOROOT").strip())
    notices.toolchain([root / "LICENSE", root / "PATENTS"], directory)
