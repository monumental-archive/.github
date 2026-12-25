"""Run a program under a memory ceiling and a CPU limit it learns (#3164, #3173).

`belt limited --data <bytes> [--limits <directory>] <program> [<argument>…]`
runs the program (a path) in a child, waits for it and exits as it did, 128
and the signal's number where a signal ended it. The limits are set in the
child before it becomes the program (`os.execv`), so they hold from its
first instruction, every process it starts inherits them, and no caller's
own is touched. The child also puts back the default of each signal Python
ignores (IGNORED).

THE MEMORY CEILING (#3164) is RLIMIT_DATA: an allocation past it fails in
the process that asked. Not RLIMIT_AS: a Go program reserves address space
it never uses, and under RLIMIT_AS an empty Go test does not start below
1 GiB. Only Linux enforces it (`enforced`): macOS refuses any finite
RLIMIT_DATA, so there, and anywhere else, there is no ceiling. CEILING is
the figure every caller passes.

THE CPU LIMIT (#3173) is RLIMIT_CPU, which a busy runner cannot trip as it
trips a clock. `--limits` names a directory the caller made for one mutation
run. There a program's first run that exits 0, the unmutated one, leaves its
CPU time, user and system; every later run of it is held to FACTOR times
that and FLOOR seconds more. macOS only signals at the limit, so a program
that ignores the signal, as Go does, is not ended there (measured,
go1.27.5). A program with no record yet has no CPU limit,
and without `--limits` nothing is recorded or limited. It is an argument and
never a variable, which the tool that starts the tests would pass on: that
tool runs under the ceiling too, and would be recorded and then limited,
with all it starts.

A program is known by its file name and its working directory (`record`). Go
names a test binary by the last element of its package's path, so two
packages can share a name; `go test` and cargo each run a test binary in its
own package's directory (measured, go1.27.5 and cargo 1.100.0).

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
import hashlib
import os
import resource
import signal
import sys
from pathlib import Path
from typing import NoReturn

from belt import tool_run
from belt.tree import ROOT

# The most data each process can hold, in bytes: 2 GiB. The largest honest
# one measured, go's linker, took 548 MB, and four workers at it are half of
# a 16 GiB runner (#3164).
CEILING = 2 << 30
# What Python ignores from its start. An ignored signal stays ignored across
# `execv`, so the child puts these back, as `subprocess` does in its own.
IGNORED = (signal.SIGPIPE, signal.SIGXFSZ)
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


def under(data: int, command: list[str], limits: Path | None = None) -> list[str]:
    """Spell a command so that it runs under a ceiling.

    `limits` is for a test program alone: the mutation run's directory of
    records, which hold it to a CPU limit too. An empty command leaves
    what a tool puts before each test program it starts.

    Returns:
        The belt, started as every belt command is, then the command.

    """
    belt = [sys.executable, "-I", str(ROOT)]
    learnt = [] if limits is None else ["--limits", str(limits)]
    return [*belt, "limited", "--data", str(data), *learnt, *command]


def become(data: int, seconds: int | None, command: list[str]) -> NoReturn:
    """Become the program under its limits, in the child.

    It does not return: this process becomes the program, or ends in
    `tool_run.unstarted`'s refusal when the program cannot be run.
    """
    for number in IGNORED:
        signal.signal(number, signal.SIG_DFL)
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


def record(limits: Path, program: str) -> Path:
    """Name a program's record: its file name, and its working directory's.

    Returns:
        The record's path, the directory in it as a digest.

    """
    here = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()
    return limits / f"{Path(program).name}.{here}.cpu"


def learning(data: int, limits: Path, command: list[str]) -> int:
    """Run the program under the CPU limit its record gives, or record it.

    Returns:
        Its exit status, negative for a signal's number.

    """
    known = record(limits, command[0])
    if not known.exists():
        code, spent = finished(data, None, command)
        if code == 0:
            # Whole when it appears: another run may be looking for it.
            draft = known.with_suffix(f".{os.getpid()}")
            draft.write_text(f"{spent}\n")
            draft.replace(known)
        return code
    seconds = round(float(known.read_text()) * FACTOR) + FLOOR
    code, spent = finished(data, seconds, command)
    if code < 0 and round(spent) >= seconds:
        with (limits / "ended").open("a") as ended:
            ended.write(f"{Path(command[0]).name}\n")
    return code


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    data: int
    limits: Path | None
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
    parser.add_argument(
        "--limits",
        type=Path,
        help="the run's directory of CPU times, to learn and hold the program's",
    )
    parser.add_argument("program", help="the program's path")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    command = [args.program, *args.arguments]
    if args.limits is None:
        code, _ = finished(args.data, None, command)
    else:
        code = learning(args.data, args.limits, command)
    return tool_run.status(code)
