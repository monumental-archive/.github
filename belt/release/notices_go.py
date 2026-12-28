"""List what a Go program compiles in, for its notices (#3447).

The Go half of the licence texts a release ships (#3416): the modules
compiled into the shipped commands, by the toolchain's own listing, and
the notices of the toolchain itself, whose standard library is compiled
into every one of them. No tool reads a licence here: a copy needs no
recognising.

`go` is the caller's pinned one, on PATH.
"""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

# One line per package: a standard one names no module and prints an
# empty line.
MODULE = (
    '{{with .Module}}{{.Main}}{{"\\t"}}{{.Path}}{{"\\t"}}{{.Version}}'
    '{{"\\t"}}{{.Dir}}{{end}}'
)
# What a Go toolchain ships at its root for its standard library.
TOOLCHAIN_NOTICES = ("LICENSE", "PATENTS")


@dataclass(frozen=True, order=True)
class Module:
    """One module compiled in, at the version go.mod resolves."""

    name: str
    version: str
    # The source the build used.
    source: Path


def answer(*arguments: str, **settings: str) -> str:
    """Ask go under these settings, its own words on stderr where it fails.

    Returns:
        What it printed.

    """
    return subprocess.run(
        ["go", *arguments],
        check=True,
        env=os.environ | settings,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout


def modules(commands: list[str], target: str) -> list[Module]:
    """List the modules compiled into any of the commands, for the target.

    The target is named as the class names one, `<goos>-<goarch>`.
    The main module is the repository's own code, under its own
    `LICENSES/`, and is left out.

    Returns:
        Each module once, in name order.

    """
    goos, _, goarch = target.partition("-")
    listed = answer("list", "-deps", "-f", MODULE, *commands, GOOS=goos, GOARCH=goarch)
    found: set[Module] = set()
    for line in listed.splitlines():
        if not line:
            continue
        main, name, version, source = line.split("\t")
        if main == "false":
            found.add(Module(name, version, Path(source)))
    return sorted(found)


def toolchain_notices() -> list[Path]:
    """Name the notices of the toolchain that builds the commands.

    Returns:
        Its `LICENSE` and `PATENTS`.

    """
    root = Path(answer("env", "GOROOT").strip())
    return [root / name for name in TOOLCHAIN_NOTICES]
