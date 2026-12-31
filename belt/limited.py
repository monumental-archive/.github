"""Run a program under a memory cap and a CPU limit it learns (#3211, #3173).

    belt limited --data <bytes> --capped <file>
        [--limits <directory> [--order <file>]] <program> [<argument>…]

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
is ended in under a second, and every run the cap ends is written down:
`--capped` names a file, which takes the program's file name, a line for each
run in which the kernel killed a process. No cap is set without one. Not a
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
and without `--limits` nothing is recorded or limited. It is an argument and
never a variable, which the tool that starts the tests would pass on: a tool
started under a cap would then be recorded and limited too, with all it
starts.

THE ORDER (#3249, #3898). `--order` names nextest's configuration of a
mutation run, which the caller made empty. A test is added there, named by
the binary and the test nextest hands it (BINARY, TEST), for one of two
things it did:

- It was slow unmutated. The run that leaves its record gives it a priority
  of minus the whole seconds it took, LAST at the least. So in every mutant's
  run nextest starts the slow tests last, after the quick one that would have
  waited for them. It is clock time, since a test that waits makes a mutant
  wait as long. One that rounds to no second keeps nextest's own place, 0.
- It caught a mutant. A run that has a record and ends in anything but 0,
  whatever ended it, gives it FIRST, so nextest starts it before the rest for
  every mutant after. It is written once however many mutants the test
  catches: the run that makes the file `<record>.first`, the record's name
  with that suffix, writes it, and only one run can make it.

nextest obeys the first block that names a test, and the unmutated run's is
the earlier, so a slow test that catches a mutant still starts last. Tests
end at once, so each block is written under a lock (belt/locked.py),
`<file>.lock`: a file of its own, since nextest reads this one.

HOW A PROGRAM IS KNOWN (`record`). By its file name, its working directory
and its arguments. Two packages can share a test program's name, and cargo
runs each in its own package's directory (measured, cargo 1.100.0). The
arguments name the test (#3217): nextest starts a test program once to list
its tests and once for each, so a record without them would be the
listing's, and hold every test to the floor. So a tool whose unmutated run
and mutants differ in their arguments learns nothing here.

`ended`, in the same directory, takes the program's file name, a line for
each run the CPU limit ended: one a signal ended whose CPU time had come to
its limit. The time is read to the nearest second, as the limit is whole
seconds: Linux counts it in ticks and then reports the exact time, up to a
millisecond short of the limit it was ended at (0.9996 s of 1, measured).
"""

import argparse
import hashlib
import os
import resource
import signal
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
# How nextest names a test to the program it starts for it, and the first and
# the last place it has to give one.
BINARY = "NEXTEST_BINARY_ID"
TEST = "NEXTEST_TEST_NAME"
FIRST = 100
LAST = -100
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


def close(group: Path, cap: limits.Cap, program: str) -> None:
    """End a capped program's group, and note a run the cap ended.

    A group the child could not make is not there, and the child has said so.
    """
    if not group.is_dir():
        return
    events = (group / "memory.events").read_text().split()
    removed(group)
    if events[events.index("oom_kill") + 1] != "0":
        note(cap.capped, program)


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


def finished(cap: limits.Cap, seconds: int | None, command: list[str]) -> End:
    """Run the program in a child, and wait for it.

    Returns:
        How it ended.

    """
    scope = own().parent if limits.enforced() else None
    began = time.monotonic()
    child = os.fork()
    if child == 0:
        if scope is not None:
            settings = {"memory.max": str(cap.data), "memory.swap.max": "0"}
            enter(scope / f"p{os.getpid()}", settings)
        become(command, seconds)
    _, status, used = os.wait4(child, 0)
    took = time.monotonic() - began
    if scope is not None:
        close(scope / f"p{child}", cap, command[0])
    code = os.waitstatus_to_exitcode(status)
    return End(code, used.ru_utime + used.ru_stime, took)


def record(kept: Path, command: list[str]) -> Path:
    """Name the record of a program with these arguments.

    Returns:
        The record's path: the program's file name, then a digest of its
        working directory and its arguments, apart by the one character
        neither can hold.

    """
    program, *arguments = command
    known = "\0".join([str(Path.cwd()), *arguments])
    digest = hashlib.sha256(os.fsencode(known)).hexdigest()
    return kept / f"{Path(program).name}.{digest}.cpu"


def place(order: Path, priority: int) -> None:
    """Have nextest start this test at a priority, the higher the sooner.

    A program nextest started for no test has no place.

    Raises:
        findings.RefusedError: a name holds the quote that would end it in
            the file.

    """
    binary, test = os.environ.get(BINARY), os.environ.get(TEST)
    if binary is None or test is None:
        return
    for name in (binary, test):
        if "'" in name:
            raise findings.RefusedError(
                "nextest cannot be told when to start it: its name holds a quote",
                subject=name,
            )
    with locked.exclusive(Path(f"{order}.lock")), order.open("a") as blocks:
        blocks.write(
            "[[profile.default.overrides]]\n"
            f"filter = 'binary_id(={binary}) & test(={test})'\n"
            f"priority = {priority}\n"
        )


def first_catch(known: Path) -> bool:
    """Mark that the program with this record has caught a mutant.

    Returns:
        Whether this run is the first to mark it.

    """
    try:
        with known.with_suffix(".first").open("x"):
            return True
    except FileExistsError:
        return False


def learning(
    cap: limits.Cap, known: Path, order: Path | None, command: list[str]
) -> int:
    """Run the program under the CPU limit its record gives, or record it.

    Where there is an `order`, the run that is recorded takes a slow test's
    place in it, and the first to catch a mutant takes the first.

    Returns:
        Its exit status, negative for a signal's number.

    """
    seconds = None
    if known.exists():
        seconds = round(float(known.read_text()) * FACTOR) + FLOOR
    end = finished(cap, seconds, command)
    if seconds is None:
        if end.code == 0:
            # Whole when it appears: another run may be looking for it.
            draft = known.with_suffix(f".{os.getpid()}")
            draft.write_text(f"{end.spent}\n")
            draft.replace(known)
            whole = round(end.took)
            if order is not None and whole > 0:
                place(order, max(-whole, LAST))
        return end.code
    if end.code < 0 and round(end.spent) >= seconds:
        note(known.with_name(limits.ENDED), command[0])
    if order is not None and end.code != 0 and first_catch(known):
        place(order, FIRST)
    return end.code


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    scope: bool
    data: int | None
    capped: Path | None
    limits: Path | None
    order: Path | None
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
        "--capped", type=Path, help="the file that takes each run the cap ended"
    )
    parser.add_argument(
        "--limits",
        type=Path,
        help="the run's directory of CPU times, to learn and hold the program's",
    )
    parser.add_argument(
        "--order",
        type=Path,
        help="nextest's configuration of the run, to take the program's place in",
    )
    parser.add_argument("program", help="the program")
    parser.add_argument("arguments", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    command = [args.program, *args.arguments]
    cap: limits.Cap | None = None
    match args.data, args.capped:
        case int(data), Path() as capped:
            cap = limits.Cap(data, capped)
        case None, None if args.scope:
            pass
        case _:
            parser.error(
                "a cap is --data and --capped, and is required without --scope"
            )
    if args.scope:
        share()
    if cap is None:
        become(command)
    if args.limits is None:
        code = finished(cap, None, command).code
    else:
        code = learning(cap, record(args.limits, command), args.order, command)
    return tool_run.status(code)
