"""Run a program under a memory cap and a CPU limit it learns, or time it.

    belt limited --data <bytes> [--capped <file>]
        [--limits <directory> [--order <file> | --given]]
        <program> [<argument>…]
    belt limited [--data <bytes>] --times <file> <program> [<argument>…]

runs the program in a child, waits for it and exits as it did, 128 and the
signal's number where a signal ended it. The limits are set in the child
before it becomes the program (`tool_run.become`), so they hold from its first
instruction, every process it starts is held by them, and no caller's own is
touched. The child also puts back the default of each signal Python ignores
(IGNORED).

THE MEMORY CAP (#3211) is on memory in use, set on a cgroup of the program's
own: `memory.max`, with no swap. At the cap the kernel kills a process of
the group, the one that holds the most, and counts the kill. So a program
that reserves what it never uses is not refused, one that grows without end
is ended in under a second, and every run the cap ends is said: `--capped`
names a file, which takes the program's file name, a line for each run in
which the kernel killed a process, and without one the command says it on its
own standard error, where nextest shows it with the test (#3466). Not a
limit on reservation, which the kernel enforces by refusal and reports to
nobody: RLIMIT_AS refused Go's address space (#3164) and RLIMIT_DATA thread
stacks. What a program left behind ends with its group.

WHERE THE GROUP IS MADE. Only the owner of a cgroup makes one in it, so a
session of the mutation run starts its tool in a scope that systemd's user
manager makes and delegates (belt/limits.py's `scoped`; belt/session.py).
`--scope` is that scope's first process: a group that hands its controllers
down holds no process itself, so it moves to `<scope>/tool` and hands down `memory`, and
then becomes the tool, or runs it under the cap where it is given one. A
capped program's group, `<scope>/p<pid>`, is made beside the group of the
process that starts it, so it is never inside another's. A cap that cannot
be set is refused by the name of the file that refused it.

Only Linux has cgroups (belt/limits.py's `enforced`): anywhere else there is
no scope and no cap, and `--data` holds a program to nothing.

THE CPU LIMIT (#3173) is RLIMIT_CPU, which a busy runner cannot trip as it
trips a clock. `--limits` names a directory the caller made for one mutation
run. There a program's first run that exits 0, the unmutated one, leaves its
CPU time, user and system; every later run of it is held to FACTOR times
that and FLOOR seconds more. macOS only signals at the limit, so a program
that ignores the signal, as Go does, is not ended there (measured,
go1.27.5). A program with no record yet has no CPU limit,
and without `--limits` no program leaves one or is held to one. It is an argument and
never a variable, which the tool that starts the tests would pass on: a tool
started under a cap would then be recorded and limited too, with all it
starts.

THE ORDER (#3249). `--order` names nextest's configuration of a mutation run,
which the caller made empty. The run that leaves a test's record adds the test
there, named by the binary and the test nextest hands it (BINARY, TEST), at a
priority of minus the whole seconds it took, LAST at the least
(belt/limits.py's `place`). So in every mutant's run nextest starts the slow
tests last, after the quick one that would have waited for them. It is clock
time, since a test that waits makes a mutant wait as long. One that rounds to
no second keeps nextest's own place, 0. Tests end at once, so each block is
written under a lock (belt/locked.py), `<file>.lock`: a file of its own, since
nextest reads this one.

THE TIMES GIVEN (#3466). `--given` says the directory's records came from
another run, the gate's test job, with no unmutated run in this one. A
program with no record is then held to no CPU limit, and leaves none: what
runs is a mutant, which says nothing of what the test takes.

HOW A PROGRAM IS KNOWN (`record`). One nextest starts for a test, by the
binary and the test nextest names, the names its times are kept under (#3466).
Any other, by its file name, its working directory and its arguments. Two
packages can share a test program's name, and cargo runs each in its own
package's directory (measured, cargo 1.100.0). nextest starts a test program
to list its tests too (#3217), and the arguments keep that apart. So a tool
whose unmutated run and mutants differ in their arguments learns nothing here.

THE TIMES (#3466). `--times` is the gate's test job's: it names a file, which
takes a line for each test nextest starts that exits 0, `{"unit": "<binary>
<test>", "cpu": <seconds>, "wall": <seconds>}`, named as belt/shard_times.py
names a nextest test. The program is held to no CPU limit. The gate keeps them
for the mutation runs, whose limits and order they give without an unmutated
run.

`ended`, in the directory `--limits` names, takes the program's file name, a
line for each run the CPU limit ended: one a signal ended whose CPU time had
come to its limit. The time is read to the nearest second, as the limit is
whole seconds: Linux counts it in ticks and then reports the exact time, up to
a millisecond short of the limit it was ended at (0.9996 s of 1, measured).
"""

import argparse
import hashlib
import json
import os
import resource
import signal
import sys
import time
from contextlib import contextmanager
from errno import EBUSY
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, NoReturn

from belt import findings, limits, locked, tool_run

if TYPE_CHECKING:
    from collections.abc import Generator

# What Python ignores from its start. An ignored signal stays ignored across
# an exec, so the child puts these back, as `subprocess` does in its own.
IGNORED = (signal.SIGPIPE, signal.SIGXFSZ)
# What a mutant's tests are given: this many times what they took unmutated,
# and in seconds the least, or what is added to it.
FACTOR = 10
FLOOR = 30
# How nextest names a test to the program it starts for it.
BINARY = "NEXTEST_BINARY_ID"
TEST = "NEXTEST_TEST_NAME"
# The kernel's own: where cgroups are, and which one this process is in.
CGROUPS = Path("/sys/fs/cgroup")
OWN = Path("/proc/self/cgroup")
# How often a group whose processes are being killed is looked at, in seconds.
TICK = 0.001


class End(NamedTuple):
    """How a program's run ended."""

    # Its exit status, negative for a signal's number.
    code: int
    # The CPU time it took, user and system, and the clock's, in seconds.
    spent: float
    took: float


class Held(NamedTuple):
    """A cap on a program's memory, and the file a run it ends is written to."""

    data: int
    # None where the command says it itself.
    capped: Path | None


@contextmanager
def kernel(path: Path) -> Generator[Path]:
    """Name the file the kernel refuses, whatever is done to it.

    Yields:
        The file.

    Raises:
        findings.RefusedError: the kernel's reason, naming the file.

    """
    try:
        yield path
    except OSError as err:
        raise findings.RefusedError(
            f"the memory cap cannot be set: {err.strerror}", subject=str(path)
        ) from err


def own() -> Path:
    """Find the cgroup this process is in.

    Returns:
        Its directory.

    """
    with kernel(OWN) as listed:
        return CGROUPS / listed.read_text().strip().removeprefix("0::/")


def enter(group: Path, settings: dict[str, str]) -> None:
    """Make a cgroup with these settings, and move this process into it."""
    with kernel(group):
        group.mkdir()
    for name, value in (settings | {"cgroup.procs": str(os.getpid())}).items():
        with kernel(group / name) as setting:
            setting.write_text(value)


def share() -> None:
    """Ready the scope this process is the first of to hold capped programs."""
    scope = own()
    enter(scope / "tool", {})
    with kernel(scope / "cgroup.subtree_control") as handed:
        handed.write_text("+memory")


def removed(group: Path) -> None:
    """Remove a cgroup, and end every process still in it.

    A process that is being killed keeps its group a moment longer.

    Raises:
        OSError: the kernel keeps the group for another reason.

    """
    while True:
        (group / "cgroup.kill").write_text("1")
        try:
            group.rmdir()
        except OSError as err:
            if err.errno != EBUSY:
                raise
            time.sleep(TICK)
        else:
            return


def close(group: Path, cap: Held, program: str) -> None:
    """End a capped program's group, and say that the cap ended a run.

    A group the child could not make is not there, and the child has said so.
    """
    if not group.is_dir():
        return
    events = (group / "memory.events").read_text().split()
    removed(group)
    if events[events.index("oom_kill") + 1] == "0":
        return
    if cap.capped is not None:
        note(cap.capped, program)
        return
    sys.stderr.write(
        f"belt limited: {Path(program).name}: the memory cap of {cap.data} bytes"
        " ended a process of it\n"
    )


def note(path: Path, program: str) -> None:
    """Write that a run of a program ended at a limit."""
    with path.open("a") as notes:
        notes.write(f"{Path(program).name}\n")


def become(command: list[str], seconds: int | None = None) -> NoReturn:
    """Become the program, under a CPU limit where one is given.

    It does not return: this process becomes the program, or ends in
    `tool_run.unstarted`'s refusal when the program cannot be run.
    """
    for number in IGNORED:
        signal.signal(number, signal.SIG_DFL)
    if seconds is not None:
        # Both figures: a Go program ignores the signal the lower one sends.
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    tool_run.become(command)


def finished(cap: Held | None, seconds: int | None, command: list[str]) -> End:
    """Run the program in a child, and wait for it.

    Returns:
        How it ended.

    """
    capped = (cap, own().parent) if cap is not None and limits.enforced() else None
    began = time.monotonic()
    child = os.fork()
    if child == 0:
        if capped is not None:
            held, scope = capped
            settings = {"memory.max": str(held.data), "memory.swap.max": "0"}
            enter(scope / f"p{os.getpid()}", settings)
        become(command, seconds)
    _, status, used = os.wait4(child, 0)
    took = time.monotonic() - began
    if capped is not None:
        held, scope = capped
        close(scope / f"p{child}", held, command[0])
    code = os.waitstatus_to_exitcode(status)
    return End(code, used.ru_utime + used.ru_stime, took)


def started() -> str | None:
    """Read the test nextest started this program for.

    Returns:
        The test as belt/shard_times.py names it, its binary and its name;
        None where nextest started it for no test, as for its listing, or did
        not start it.

    """
    binary, test = os.environ.get(BINARY), os.environ.get(TEST)
    return None if binary is None or test is None else f"{binary} {test}"


def record(kept: Path, command: list[str]) -> Path:
    """Name the record of a program with these arguments.

    Returns:
        The record's path: a nextest test's own, else the program's file name,
        then a digest of its working directory and its arguments, apart by the
        one character neither can hold.

    """
    unit = started()
    if unit is not None:
        return limits.record(kept, unit)
    program, *arguments = command
    known = "\0".join([str(Path.cwd()), *arguments])
    digest = hashlib.sha256(os.fsencode(known)).hexdigest()
    return kept / f"{Path(program).name}.{digest}.cpu"


def place(order: Path, took: float) -> None:
    """Have nextest start this test after every quicker one.

    A program nextest started for no test has no place.
    """
    unit = started()
    if unit is None:
        return
    block = limits.place(unit, took)
    with locked.exclusive(Path(f"{order}.lock")), order.open("a") as blocks:
        blocks.write(block)


def learning(
    cap: Held | None,
    known: Path,
    order: Path | None,
    command: list[str],
    *,
    given: bool,
) -> int:
    """Run the program under the CPU limit its record gives, or record it.

    The run that is recorded takes its place in `order`, where there is one.
    None is where the records were `given`.

    Returns:
        Its exit status, negative for a signal's number.

    """
    seconds = None
    if known.exists():
        seconds = round(float(known.read_text()) * FACTOR) + FLOOR
    end = finished(cap, seconds, command)
    if seconds is None:
        if end.code == 0 and not given:
            # Whole when it appears: another run may be looking for it.
            draft = known.with_suffix(f".{os.getpid()}")
            draft.write_text(f"{end.spent}\n")
            draft.replace(known)
            if order is not None:
                place(order, end.took)
    elif end.code < 0 and round(end.spent) >= seconds:
        note(known.with_name(limits.ENDED), command[0])
    return end.code


def timed(cap: Held | None, times: Path, command: list[str]) -> int:
    """Run the program, and write down what its test took (#3466).

    Returns:
        Its exit status, negative for a signal's number.

    """
    end = finished(cap, None, command)
    unit = started()
    if end.code == 0 and unit is not None:
        line = {"unit": unit, "cpu": end.spent, "wall": end.took}
        with times.open("a") as lines:
            lines.write(f"{json.dumps(line)}\n")
    return end.code


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    scope: bool
    data: int | None
    capped: Path | None
    limits: Path | None
    order: Path | None
    given: bool
    times: Path | None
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
        "--scope",
        action="store_true",
        help="ready the scope this is the first process of",
    )
    parser.add_argument("--data", type=int, help="the most memory it can use, in bytes")
    parser.add_argument(
        "--capped",
        type=Path,
        help="the file that takes each run the cap ended, in place of stderr",
    )
    parser.add_argument(
        "--limits",
        type=Path,
        help="the run's directory of CPU times, to learn and hold the program's",
    )
    learnt = parser.add_mutually_exclusive_group()
    learnt.add_argument(
        "--order",
        type=Path,
        help="nextest's configuration of the run, to take the program's place in",
    )
    learnt.add_argument(
        "--given",
        action="store_true",
        help="the directory's times are another run's: learn none",
    )
    parser.add_argument(
        "--times",
        type=Path,
        help="the file that takes what each test took",
    )
    parser.add_argument("program", help="the program")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    command = [args.program, *args.arguments]
    if args.data is None:
        if args.capped is not None:
            parser.error("--capped takes what a cap ended: give one with --data")
        if not args.scope and args.times is None:
            parser.error("nothing to hold it to: give --data, --scope or --times")
    cap = None if args.data is None else Held(args.data, args.capped)
    if args.scope:
        share()
    if args.times is not None:
        code = timed(cap, args.times, command)
    elif args.limits is not None:
        known = record(args.limits, command)
        code = learning(cap, known, args.order, command, given=args.given)
    elif cap is not None:
        code = finished(cap, None, command).code
    else:
        become(command)
    return tool_run.status(code)
