"""Run a program under a memory ceiling and a CPU limit it learns (#3164, #3173).

`belt limited --data <bytes> <program> [<argument>…]` runs the program (a
path) in a child, waits for it and exits as it did, 128 and the signal's
number where a signal ended it. The limits are set in the child before it
becomes the program (`os.execv`), so they hold from its first instruction,
every process it starts inherits them, and no caller's own is touched.

THE MEMORY CEILING (#3164) is RLIMIT_DATA: an allocation past it fails in
the process that asked. Not RLIMIT_AS: a Go program reserves address space
it never uses, and under RLIMIT_AS an empty Go test does not start below
1 GiB. Only Linux enforces it (`enforced`): macOS refuses any finite
RLIMIT_DATA, so there, and anywhere else, there is no ceiling. CEILING is
the figure every caller passes.

THE CPU LIMIT (#3173) is RLIMIT_CPU, which a busy runner cannot trip as it
trips a clock. ORG_LIMITS_DIR names a directory the caller made for one
mutation run. There a program's first run that exits 0, the unmutated one,
leaves its CPU time, user and system, in `<program's file name>.cpu`; every
later run of a program by that name is held to FACTOR times that and FLOOR
seconds more. A program with no record yet has no CPU limit, and with no
ORG_LIMITS_DIR nothing is recorded or limited.

`ended`, in the same directory, takes the program's file name, a line for
each run the CPU limit ended: one a signal ended whose CPU time had come to
its limit. The time is read to the nearest second, as the limit is whole
seconds: Linux counts it in ticks and then reports the exact time, up to a
millisecond short of the limit it was ended at (0.9996 s of 1, measured).
A run the ceiling ended is not there: the kernel refuses the allocation and
sends no signal, so the program exits as for any failed test, and nothing
tells the two apart.

`under` spells the command for a caller that starts a program this way.
"""

import argparse
import os
import resource
import sys
from pathlib import Path
from typing import NoReturn

from belt import tool_run
from belt.tree import ROOT

LIMITS_DIR = "ORG_LIMITS_DIR"
# The most data each process can hold, in bytes: 2 GiB. The largest honest
# one measured, go's linker, took 548 MB, and four workers at it are half of
# a 16 GiB runner (#3164).
CEILING = 2 << 30
# What a mutant's tests are given: this many times what they took unmutated,
# and in seconds the least, or what is added to it.
FACTOR = 10
FLOOR = 30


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


def become(data: int, seconds: int | None, command: list[str]) -> NoReturn:
    """Become the program under its limits, in the child.

    It does not return: this process becomes the program, or ends in
    `tool_run.unstarted`'s refusal when the program cannot be run.
    """
    if enforced():
        resource.setrlimit(resource.RLIMIT_DATA, (data, data))
    if seconds is not None:
        # Both figures: a Go program ignores the signal the lower one sends.
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    try:
        os.execv(command[0], command)
    except OSError as err:
        tool_run.unstarted(err, command[0])


def finished(data: int, seconds: int | None, command: list[str]) -> tuple[int, float]:
    """Run the program in a child, and wait for it.

    Returns:
        Its exit status, negative for a signal's number, and the CPU
        time it took, user and system, in seconds.

    """
    child = os.fork()
    if child == 0:
        become(data, seconds, command)
    _, status, used = os.wait4(child, 0)
    return os.waitstatus_to_exitcode(status), used.ru_utime + used.ru_stime


def learning(data: int, folder: Path, command: list[str]) -> int:
    """Run the program under the CPU limit its record gives, or record it.

    Returns:
        Its exit status, negative for a signal's number.

    """
    name = Path(command[0]).name
    record = folder / f"{name}.cpu"
    if not record.exists():
        code, spent = finished(data, None, command)
        if code == 0:
            # Whole when it appears: another run may be looking for it.
            draft = folder / f"{name}.{os.getpid()}"
            draft.write_text(f"{spent}\n")
            draft.replace(record)
        return code
    seconds = round(float(record.read_text()) * FACTOR) + FLOOR
    code, spent = finished(data, seconds, command)
    if code < 0 and round(spent) >= seconds:
        with (folder / "ended").open("a") as ended:
            ended.write(f"{name}\n")
    return code


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    data: int
    program: str
    arguments: list[str]


def main(argv: list[str]) -> int:
    """Run the program under its limits.

    Returns:
        Its status as the shell reads it.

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
    command = [args.program, *args.arguments]
    folder = os.environ.get(LIMITS_DIR)
    if folder:
        return tool_run.status(learning(args.data, Path(folder), command))
    code, _ = finished(args.data, None, command)
    return tool_run.status(code)
