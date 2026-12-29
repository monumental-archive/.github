"""Hold a packaged pgrx library to the glibc its class promises (#1380).

Org canon: docs/release.md, "pgrx extensions build inside the Postgres
consumers run". The base-image mapping (docker/pgrx-base-images.toml)
names a floor, the glibc every consumer has at least. A library that
needs a newer symbol fails here, and not when Postgres loads it on
Debian 12.

    belt glibc-floor PKGROOT FLOOR

It reads the dynamic symbols of the packaged library by readelf, as the
runner carries it: binutils is no pin of the belt's. A readelf that
could not read the library, or that is not there, is a refusal in its
own words, and "no versioned glibc symbols" is said only of a table it
printed (#3636). Its status alone does not say so: of a library cut
short it prints its errors and no table, and ends 0 (binutils 2.46).

Exit status: 0 the library is within the floor, or takes no versioned
symbol from glibc; 1 it is above the floor, or nothing is packaged;
else readelf's.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings, tool_run, workflow_command
from belt.typed_std import required

if TYPE_CHECKING:
    from typing import NoReturn

READELF = "readelf"
# How the table opens, which readelf prints of every shared library it can
# read, one that takes nothing from glibc too.
TABLE = "Symbol table '.dynsym' contains "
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


def library(pkgroot: Path) -> Path:
    """Find the shared library a package root holds.

    Returns:
        The first one found.

    Raises:
        findings.RefusedError: there is none. A directory that cannot be
            read is `_unread`'s.

    """
    for top, _, files in pkgroot.walk(on_error=_unread):
        for name in files:
            path = top / name
            if path.suffix == ".so" and path.is_file(follow_symlinks=False):
                return path
    raise findings.RefusedError("no shared library packaged", annotate=True)


def symbols(so: Path) -> str:
    """Read a library's dynamic symbols, passing on what readelf warns of.

    Returns:
        The table readelf printed.

    Raises:
        findings.RefusedError: readelf failed, or printed no table, in its
            own words and with its status, 1 where that was 0. One that
            cannot be started is `tool_run.unstarted`'s.

    """
    try:
        done = subprocess.run(
            [READELF, "--dyn-syms", "--wide", str(so)], capture_output=True
        )
    except OSError as err:
        tool_run.unstarted(err, READELF)
    table, said = os.fsdecode(done.stdout), os.fsdecode(done.stderr)
    if done.returncode != 0 or TABLE not in table:
        raise findings.RefusedError(
            f"could not read the dynamic symbols of {so.name}",
            said.splitlines(),
            subject=READELF,
            status=tool_run.status(done.returncode) or 1,
            annotate=True,
        )
    sys.stderr.write(said)
    return table


def ceiling(table: str) -> Version | None:
    """Find the newest glibc a table of dynamic symbols needs.

    Returns:
        The version, or None where no symbol names one.

    """
    versions = (version(required(found, 1)) for found in NEEDED.finditer(table))
    return max(versions, default=None)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    pkgroot: Path
    floor: Version


def main(argv: list[str]) -> int:
    """Hold the packaged library to the floor.

    Returns:
        0: a library above the floor is a refusal.

    Raises:
        findings.RefusedError: the library needs a glibc above the floor.
            One that cannot be found or read is `library`'s or `symbols`'.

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
    so = library(args.pkgroot)
    needed = ceiling(symbols(so))
    if needed is None:
        workflow_command.notice("no versioned glibc symbols (static or unusual link)")
        return 0
    worst = f"GLIBC_{spelled(needed)}"
    if needed > args.floor:
        raise findings.RefusedError(
            f"{so.name} needs {worst}, above the {floor} floor the class guarantees",
            annotate=True,
        )
    workflow_command.notice(f"glibc ceiling {worst} within floor {floor}")
    return 0
