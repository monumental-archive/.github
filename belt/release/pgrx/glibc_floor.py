"""Hold a packaged pgrx library to the glibc its class promises (#1380).

Org canon: docs/release.md, "pgrx extensions build inside the Postgres
consumers run". The base-image mapping (docker/pgrx-base-images.toml)
names a floor, the glibc every consumer has at least. A library that
needs a newer symbol fails here, and not when Postgres loads it on
Debian 12.

    belt glibc-floor PKGROOT FLOOR

It reads the dynamic symbols of every packaged library by readelf, as the
runner carries it: binutils is no pin of the belt's. A readelf that is
not there, that fails or that writes an error is a refusal in its own
words (#3636). Its status alone does not say it could not look: of a
damaged library it can print errors, or nothing, and end 0 (binutils
2.46). So a library with no versioned glibc symbol is red too, with what
readelf printed. A pgrx library is Rust linked against the server's
glibc and always needs one.

Exit status: 0 every library is within the floor; 1 one is above it or
has no versioned glibc symbol, or nothing is packaged; else readelf's.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, tool_run, workflow_command
from belt.typed_std import required

if TYPE_CHECKING:
    from typing import NoReturn

READELF = "readelf"
# How a line opens in which readelf says what it could not read.
ERROR = "readelf: Error:"
# The version readelf prints after a symbol's name, `strlen@GLIBC_2.17 (2)`.
# glibc's private symbols, `@GLIBC_PRIVATE`, have none.
NEEDED = re.compile(r"@GLIBC_([0-9]+(?:\.[0-9]+)+)")

# A glibc version, compared as numbers, part by part: 2.9 is below 2.36.
type Version = tuple[int, ...]


def version(text: str) -> Version:
    """Read a version, `2.36`.

    Returns:
        Its parts, as numbers.

    """
    return tuple(int(part) for part in text.split("."))


def spelled(parts: Version) -> str:
    """Spell a version as glibc does.

    Returns:
        Its parts, joined by dots.

    """
    return ".".join(str(part) for part in parts)


def _unread(error: OSError) -> NoReturn:
    """End the walk at a directory it cannot read.

    Raises:
        findings.RefusedError: always, in the system's words.

    """
    raise findings.RefusedError(
        f"could not read the package: {error}", annotate=True
    ) from error


def libraries(pkgroot: Path) -> list[Path]:
    """Find the shared libraries a package root holds.

    Returns:
        Every one, in order of its path.

    Raises:
        findings.RefusedError: there is none. A directory that cannot be
            read is `_unread`'s.

    """
    found = sorted(
        top / name
        for top, _, files in pkgroot.walk(on_error=_unread)
        for name in files
        if name.endswith(".so") and not (top / name).is_symlink()
    )
    if not found:
        raise findings.RefusedError("no shared library packaged", annotate=True)
    return found


def ceiling(so: Path) -> Version:
    """Find the newest glibc a library needs, passing on what readelf warns of.

    Returns:
        The version.

    Raises:
        findings.RefusedError: readelf could not read the library, in its
            own words and with its status, 1 where that was 0; or it lists
            no versioned glibc symbol, with what it printed. A readelf that
            cannot be started is `tool_run.unstarted`'s.

    """
    try:
        done = subprocess.run(
            [READELF, "--dyn-syms", "--wide", str(so)], capture_output=True
        )
    except OSError as err:
        tool_run.unstarted(err, READELF)
    table, said = os.fsdecode(done.stdout), os.fsdecode(done.stderr)
    words = decoded.lines(said)
    if done.returncode != 0 or any(line.startswith(ERROR) for line in words):
        raise findings.RefusedError(
            f"could not read the dynamic symbols of {so.name}",
            words,
            subject=READELF,
            status=tool_run.status(done.returncode) or 1,
            annotate=True,
        )
    versions = [version(required(found, 1)) for found in NEEDED.finditer(table)]
    if not versions:
        raise findings.RefusedError(
            f"{so.name} has no versioned glibc symbol, and a pgrx library always"
            " needs one",
            [*decoded.lines(table), *words],
            annotate=True,
        )
    workflow_command.say_lines(said, stream=sys.stderr)
    return max(versions)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    pkgroot: Path
    floor: Version


def main(argv: list[str]) -> int:
    """Hold every packaged library to the floor.

    Returns:
        The exit status: 0 within the floor, 1 for a library above it.

    """
    parser = argparse.ArgumentParser(
        prog="belt glibc-floor",
        description="Hold a packaged pgrx library to the glibc its class promises",
    )
    parser.add_argument("pkgroot", metavar="PKGROOT", type=Path)
    parser.add_argument("floor", metavar="FLOOR", type=version)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    floor = spelled(args.floor)
    needed = {so: ceiling(so) for so in libraries(args.pkgroot)}
    above = [so for so, worst in needed.items() if worst > args.floor]
    for so in above:
        findings.finding(
            "",
            f"{so.name} needs GLIBC_{spelled(needed[so])}, above the {floor} floor"
            " the class guarantees",
            annotate=True,
        )
    if above:
        return 1
    worst = spelled(max(needed.values()))
    workflow_command.notice(f"glibc ceiling GLIBC_{worst} within floor {floor}")
    return 0
