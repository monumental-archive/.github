"""The stand-in programs both suites plant, each text written once (#3250).

A row that stands in for `cargo`, `go` or `git` puts a program of its own
first on a PATH. macOS checks a new file the first time it runs, about a
second for each, and a hard link to a program that has run is not a new
file. So a program's text is written once in a session, and a row's
program is a hard link to it: a regular file at the row's own path, which
is what anything that resolves a path sees.

    store.plant(bins / "cargo", CARGO)            # bins/cargo, made with bins

The `store` fixture (tests/conftest.py) hands it to a row, and a row hands
it to the helper that plants for it.

The belt starts a tool it pins from mise's installs directory alone
(belt/pinned.py, #3544), so a row whose stand-in is one of those names
the directory it plants in as MISE_INSTALLS_DIR beside its PATH. Where the row
also runs a real one, that is installed there too, one copy a session:

    store.install(bins / "yq", pinned.tool("yq"))  # looked up before that

The belt starts a repository's toolchain by the path `mise which` gives
(`pinned.toolchain`, #3568), so a row that stands in for one of its commands
puts a mise beside it that names it:

    store.toolchain(bins / "cargo", CARGO)        # and bins/mise, MISE

A row whose mise answers more than that writes its own, NAMING first.

Two rules follow from the sharing. A program's text holds no row's
answers: they are in the environment it reads, or in a file beside it. And
a planted program is not written to, nor its mode changed, since every row
that has the text has the same file: the file is read-only, so a write is
refused, and a row plants again to put another program at the path. A row
that has to change its program, or whose subject is the file's own mode or
identity, writes a file of its own.
"""

import hashlib
import shutil
from typing import TYPE_CHECKING

from belt import pinned
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path

# What a stand-in for mise says to `mise which <command>` in a tree that pins
# what the row put on PATH: that one, or status 1 and mise's kind of words.
WHICH = """\
if [ "$1" = which ]; then
  command -v "$2" && exit
  echo "mise ERROR $2 is not a mise bin" >&2
  exit 1
fi
"""
# How a row's own mise begins, and the one for a row that asks nothing else.
NAMING = f"#!/usr/bin/env bash\n{WHICH}"
MISE = f"#!/bin/sh\n{WHICH}exit 99\n"


def given(pin: str) -> str:
    """Write a mise that names what is on PATH for one pin handed over.

    Asked in the belt's own tree, with that pin, and no other way (#3568).

    Returns:
        The program's text.

    """
    asked = f"-C {ROOT} which $4 --tool {pin}"
    return (
        f'#!/bin/sh\n[ "$*" = "{asked}" ] && command -v "$4" && exit\n'
        'echo "mise ERROR $4 is not a mise bin" >&2\nexit 1\n'
    )


def over(mise: str) -> str:
    """Write a mise that names what is on PATH, and is the real one otherwise.

    `mise` is the real one's path, for a row that runs a task under it.

    Returns:
        The program's text.

    """
    return f'#!/bin/sh\n{WHICH}exec {mise} "$@"\n'


def unpinned(command: str) -> str:
    """Spell the first line of the refusal of a command no mise names.

    Returns:
        The refusal's message.

    """
    return f"mise names no {command} that this repository pins"


def unasked(command: str) -> str:
    """Spell the refusal of a command where no mise is on PATH.

    Returns:
        The refusal's message.

    """
    return f"mise is not on PATH, so nothing names this repository's {command}"


def refused(task: str, command: str) -> str:
    """Spell that refusal as the finding writer prints it, NAMING answering.

    Returns:
        Its lines.

    """
    said = f"mise ERROR {command} is not a mise bin"
    lines = [f"{task}: {unpinned(command)}", *(f"  {x}" for x in (said, *pinned.PIN))]
    return "".join(f"{line}\n" for line in lines)


class Store:
    """The programs of one session, each named by a digest of its text."""

    def __init__(self, folder: Path) -> None:
        """Keep the programs in `folder`, which exists and is empty."""
        self.folder = folder

    def plant(self, path: Path, text: str) -> Path:
        """Put the program with this text at `path`, in place of what is there.

        Returns:
            `path`.

        """
        content = text.encode()
        program = self.folder / hashlib.sha256(content).hexdigest()
        if not program.exists():
            program.write_bytes(content)
            program.chmod(0o555)
        return self.link(path, program)

    def toolchain(self, path: Path, text: str) -> Path:
        """Plant a command of a toolchain, and a mise beside it that names it.

        A mise already there is the row's own, and stays.

        Returns:
            `path`.

        """
        mise = path.with_name("mise")
        if not mise.exists():
            self.plant(mise, MISE)
        return self.plant(path, text)

    def install(self, path: Path, tool: str) -> Path:
        """Put a copy of the real tool at `path`, in place of what is there.

        Returns:
            `path`.

        """
        program = self.folder / hashlib.sha256(tool.encode()).hexdigest()
        if not program.exists():
            shutil.copy(tool, program)
        return self.link(path, program)

    @staticmethod
    def link(path: Path, program: Path) -> Path:
        """Make `path` a hard link to one of the session's programs.

        The directory is made when absent.

        Returns:
            `path`.

        """
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.hardlink_to(program)
        return path
