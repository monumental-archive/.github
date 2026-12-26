"""Run a program under a memory cap and a CPU limit it learns (#3211, #3173).

    belt limited --data <bytes> --capped <file>
        [--limits <directory> [--order <file>]] <program> [<argument>…]

runs the program in a child, waits for it and exits as it did, 128 and the
signal's number where a signal ended it. The limits are set in the child
before it becomes the program (`os.execvp`), so they hold from its first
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
manager makes and delegates (`scoped`; belt/session.py). `--scope` is that
scope's first process: a group that hands its controllers down holds no
process itself, so it moves to `<scope>/tool` and hands down `memory`, and
then becomes the tool, or runs it under the cap where it is given one. A
capped program's group, `<scope>/p<pid>`, is made beside the group of the
process that starts it, so it is never inside another's. A cap that cannot
be set is refused by the name of the file that refused it.

Only Linux has cgroups (`enforced`): anywhere else there is no scope and no
cap, and `--data` holds a program to nothing. CEILING is the cap on one test
program.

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

THE ORDER (#3249). `--order` names nextest's configuration of a mutation run,
which the caller made empty. The run that leaves a test's record adds the
test there, named by the binary and the test nextest hands it (BINARY, TEST),
at a priority of minus the whole seconds it took, LAST at the least. So in
every mutant's run nextest starts the slow tests last, after the quick one
that would have waited for them. It is clock time, since a test that waits
makes a mutant wait as long. One that rounds to no second keeps nextest's own
place, 0. Tests end at once, so each block is written under a lock on the
file.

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

`each_program` spells the command that starts every test program of a
mutation run, `each_capped` that of a run which learns no CPU time, `scoped`
the one that starts a session's tool, and `noted` counts the lines either
file took.
"""

import argparse
import fcntl
import hashlib
import os
import resource
import signal
import sys
import time
from contextlib import contextmanager
from errno import EBUSY
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, NoReturn

from belt import findings, tool_run
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Generator

# The most memory one test program can use, in bytes: 2 GiB. Four at it are
# half of a 16 GiB runner (#3164).
CEILING = 2 << 30
# What Python ignores from its start. An ignored signal stays ignored across
# an exec, so the child puts these back, as `subprocess` does in its own.
IGNORED = (signal.SIGPIPE, signal.SIGXFSZ)
# What a mutant's tests are given: this many times what they took unmutated,
# and in seconds the least, or what is added to it.
FACTOR = 10
FLOOR = 30
# How nextest names a test to the program it starts for it, and the last place
# it has to give one (its priorities run from 100 to -100).
BINARY = "NEXTEST_BINARY_ID"
TEST = "NEXTEST_TEST_NAME"
LAST = -100
# The kernel's own: where cgroups are, and which one this process is in.
CGROUPS = Path("/sys/fs/cgroup")
OWN = Path("/proc/self/cgroup")
# The files of a mutation run's directory of limits that take a line for each
# test program's run a limit ended: the CPU limit, and the memory cap.
ENDED = "ended"
CAPPED = "capped"
# How often a group whose processes are being killed is looked at, in seconds.
TICK = 0.001


class Cap(NamedTuple):
    """A cap on memory in use, and where a run it ends is written."""

    data: int
    capped: Path


class End(NamedTuple):
    """How a program's run ended."""

    # Its exit status, negative for a signal's number.
    code: int
    # The CPU time it took, user and system, and the clock's, in seconds.
    spent: float
    took: float


def whole_session(capped: Path) -> Cap:
    """Cap a session whose tool starts its tests through no hook.

    Returns:
        A test program's cap for each CPU the leg may use, which is what
        as many test programs at once are held to.

    """
    return Cap(CEILING * (os.process_cpu_count() or 1), capped)


def noted(path: Path) -> int:
    """Count the runs a file names as ended at a limit.

    Returns:
        Its lines; 0 where nothing was ended, and so no file written.

    """
    return len(path.read_text().splitlines()) if path.exists() else 0


def blame(capped: int) -> str:
    """Say beside a session's exit status that the cap ended part of it.

    Returns:
        The words to put after the status; none where it ended nothing.

    """
    return "; the memory cap ended a process of it" if capped else ""


def enforced() -> bool:
    """Whether this platform holds a program to a cap.

    Returns:
        True on Linux alone.

    """
    return sys.platform == "linux"


def belt(*options: str) -> list[str]:
    """Spell this command, as every belt command is started.

    Returns:
        The interpreter, the tree and the command, then the options.

    """
    return [sys.executable, "-I", str(ROOT), "limited", *options]


def held(cap: Cap) -> list[str]:
    """Spell a cap as this command's options.

    Returns:
        The figure, and the file.

    """
    return ["--data", str(cap.data), "--capped", str(cap.capped)]


def each_capped(limits: Path) -> list[str]:
    """Spell what starts each test program of a run that learns no CPU time.

    `limits` is the mutation run's directory, which takes what the cap ends.

    Returns:
        The belt's command, the program and its arguments left to follow.

    """
    return belt(*held(Cap(CEILING, limits / CAPPED)))


def each_program(limits: Path, order: Path | None) -> list[str]:
    """Spell what starts each test program of a run that learns its CPU time.

    `limits` keeps the times too. `order` is nextest's configuration of the
    run, or None where another tool starts the tests.

    Returns:
        The belt's command, the program and its arguments left to follow.

    """
    ordering = [] if order is None else ["--order", str(order)]
    return [*each_capped(limits), "--limits", str(limits), *ordering]


def scoped(command: list[str], cap: Cap | None) -> list[str]:
    """Spell a command so that it runs in a scope systemd delegates.

    systemd-run becomes the command, so its process is the caller's child.
    It would otherwise rewrite a `${NAME}` in an argument (measured, 259).

    Returns:
        systemd-run, then the belt, which becomes the command or runs it
        under the cap.

    """
    options = [] if cap is None else held(cap)
    return [
        *("systemd-run", "--user", "--scope", "--quiet"),
        *("--expand-environment=no", "-p", "Delegate=yes", "--"),
        *belt("--scope", *options),
        *command,
    ]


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


def close(group: Path, cap: Cap, program: str) -> None:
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
    try:
        os.execvp(command[0], command)
    except OSError as err:
        tool_run.unstarted(err, command[0])


def finished(cap: Cap, seconds: int | None, command: list[str]) -> End:
    """Run the program in a child, and wait for it.

    Returns:
        How it ended.

    """
    scope = own().parent if enforced() else None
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


def record(limits: Path, command: list[str]) -> Path:
    """Name the record of a program with these arguments.

    Returns:
        The record's path: the program's file name, then a digest of its
        working directory and its arguments, apart by the one character
        neither can hold.

    """
    program, *arguments = command
    known = "\0".join([str(Path.cwd()), *arguments])
    digest = hashlib.sha256(os.fsencode(known)).hexdigest()
    return limits / f"{Path(program).name}.{digest}.cpu"


def place(order: Path, took: float) -> None:
    """Have nextest start this test after every quicker one.

    A program nextest started for no test has no place, nor has one that
    took no whole second.

    Raises:
        findings.RefusedError: a name holds the quote that would end it in
            the file.

    """
    binary, test = os.environ.get(BINARY), os.environ.get(TEST)
    seconds = round(took)
    if binary is None or test is None or seconds < 1:
        return
    for name in (binary, test):
        if "'" in name:
            raise findings.RefusedError(
                "nextest cannot be told when to start it: its name holds a quote",
                subject=name,
            )
    with order.open("a") as blocks:
        fcntl.flock(blocks, fcntl.LOCK_EX)
        blocks.write(
            "[[profile.default.overrides]]\n"
            f"filter = 'binary_id(={binary}) & test(={test})'\n"
            f"priority = {max(-seconds, LAST)}\n"
        )


def learning(cap: Cap, known: Path, order: Path | None, command: list[str]) -> int:
    """Run the program under the CPU limit its record gives, or record it.

    The run that is recorded takes its place in `order`, where there is one.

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
            if order is not None:
                place(order, end.took)
    elif end.code < 0 and round(end.spent) >= seconds:
        note(known.with_name(ENDED), command[0])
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
    cap: Cap | None = None
    match args.data, args.capped:
        case int(data), Path() as capped:
            cap = Cap(data, capped)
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
