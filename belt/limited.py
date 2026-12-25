"""Run a program under a memory cap and a CPU limit it learns (#3211, #3173).

    belt limited --data <bytes> --capped <file>
        [--limits <directory> [--by-arguments]] <program> [<argument>…]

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

HOW A PROGRAM IS KNOWN (`record`). By its file name and its working
directory. Go names a test binary by the last element of its package's path,
so two packages can share a name; `go test` and cargo each run a test binary
in its own package's directory (measured, go1.27.5 and cargo 1.100.0). With
`--by-arguments`, by its arguments too (#3217), for a tool that names the
test in them: nextest starts a test binary once to list its tests and once
for each, so a record without them is the listing's, and holds every test to
the floor. Not for Go, whose unmutated run and mutants differ in their
arguments: no mutant would find its record.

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


def each_program(limits: Path, *, by_arguments: bool) -> list[str]:
    """Spell what a tool puts before each test program it starts.

    `limits` holds each program's CPU time too, and holds it to that;
    `by_arguments` is whether one is known by its arguments as well.

    Returns:
        The belt's command, the program and its arguments left to follow.

    """
    known = ["--by-arguments"] if by_arguments else []
    return [*each_capped(limits), "--limits", str(limits), *known]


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


def finished(cap: Cap, seconds: int | None, command: list[str]) -> tuple[int, float]:
    """Run the program in a child, and wait for it.

    Returns:
        Its exit status, negative for a signal's number, and the CPU
        time it took, user and system, in seconds.

    """
    scope = own().parent if enforced() else None
    child = os.fork()
    if child == 0:
        if scope is not None:
            settings = {"memory.max": str(cap.data), "memory.swap.max": "0"}
            enter(scope / f"p{os.getpid()}", settings)
        become(command, seconds)
    _, status, used = os.wait4(child, 0)
    if scope is not None:
        close(scope / f"p{child}", cap, command[0])
    return os.waitstatus_to_exitcode(status), used.ru_utime + used.ru_stime


def record(limits: Path, program: str, arguments: list[str]) -> Path:
    """Name a program's record, by the arguments it is known by, if any.

    Returns:
        The record's path: the program's file name, then a digest of its
        working directory and those arguments, apart by the one character
        neither can hold.

    """
    known = "\0".join([str(Path.cwd()), *arguments])
    digest = hashlib.sha256(os.fsencode(known)).hexdigest()
    return limits / f"{Path(program).name}.{digest}.cpu"


def learning(cap: Cap, known: Path, command: list[str]) -> int:
    """Run the program under the CPU limit its record gives, or record it.

    Returns:
        Its exit status, negative for a signal's number.

    """
    seconds = None
    if known.exists():
        seconds = round(float(known.read_text()) * FACTOR) + FLOOR
    code, spent = finished(cap, seconds, command)
    if seconds is None:
        if code == 0:
            # Whole when it appears: another run may be looking for it.
            draft = known.with_suffix(f".{os.getpid()}")
            draft.write_text(f"{spent}\n")
            draft.replace(known)
    elif code < 0 and round(spent) >= seconds:
        note(known.with_name(ENDED), command[0])
    return code


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    scope: bool
    data: int | None
    capped: Path | None
    limits: Path | None
    by_arguments: bool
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
        "--by-arguments",
        action="store_true",
        help="know the program by its arguments too, for --limits",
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
    if args.by_arguments and args.limits is None:
        parser.error("--by-arguments says how --limits knows a program")
    if args.scope:
        share()
    if cap is None:
        become(command)
    if args.limits is None:
        code, _ = finished(cap, None, command)
    else:
        told = args.arguments if args.by_arguments else []
        code = learning(cap, record(args.limits, args.program, told), command)
    return tool_run.status(code)
