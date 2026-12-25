"""Run a program under a memory ceiling that all it starts inherits (#3164).

`belt limited --data <bytes> <program> [<argument>…]` sets RLIMIT_DATA on
itself and becomes the program (`os.execv`, so the program is a path):
the ceiling is in place before the program's first instruction, every
process it starts inherits it, and the caller's own limit is never
touched. An allocation past it fails in the process that asked.

RLIMIT_DATA AND NOT RLIMIT_AS: a Go program reserves address space it
never uses, and under RLIMIT_AS an empty Go test does not start below
1 GiB.

ONLY LINUX ENFORCES IT (`enforced`). macOS refuses any finite
RLIMIT_DATA, so there, and anywhere else, the program runs with no limit.

`under` spells the command for a caller that starts a program this way.
"""

import argparse
import os
import resource
import sys
from typing import NoReturn

from belt import tool_run
from belt.tree import ROOT


def enforced() -> bool:
    """Whether this platform holds a program to the ceiling.

    Returns:
        True on Linux alone.

    """
    return sys.platform == "linux"


def under(data: int, command: list[str]) -> list[str]:
    """Spell a command so that it runs under a ceiling.

    Returns:
        The belt, started as every belt command is, then the command.

    """
    belt = [sys.executable, "-I", str(ROOT)]
    return [*belt, "limited", "--data", str(data), *command]


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    data: int
    program: str
    arguments: list[str]


def main(argv: list[str]) -> NoReturn:
    """Become the program, under the ceiling where one is enforced.

    It does not return: this process becomes the program, or ends in
    argparse's 2 or in `tool_run.unstarted`'s refusal when the program
    cannot be run.
    """
    parser = argparse.ArgumentParser(
        prog="belt limited", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--data", type=int, required=True, help="the ceiling on its data, in bytes"
    )
    parser.add_argument("program", help="the program's path")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    if enforced():
        resource.setrlimit(resource.RLIMIT_DATA, (args.data, args.data))
    try:
        os.execv(args.program, [args.program, *args.arguments])
    except OSError as err:
        tool_run.unstarted(err, args.program)
