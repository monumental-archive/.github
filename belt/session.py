"""A tool started as the leader of a session, and ended with all it started.

A mutation tool starts compilers and test programs, and a test program
starts what it likes. When the tool returns, or gives one of them up, what
it started can live on, hold a core and hold memory (#3143). So a leg of
the mutation run starts its tool here, and what it ends is the session,
found by its members, on Linux and macOS alike: a terminate signal to each,
and a kill to whatever is still a member after the grace. What a kill does
not end is a finding, and the run's own verdict stands. Not the tool's
process group, which is one of many a session can hold: cargo-mutants gives
every cargo it starts a group of its own (#3194). No call signals a
session, so its members are listed (`members`). It is ended when the tool
returns, when the caller's block ends for any reason, and when the leg
itself is told to stop by a terminate signal or an interrupt. A stopped leg
exits 128 and the signal's number, as a shell gives it.

    status, said = in_session(argv, env, cwd, cap)

runs a tool to its end, and

    status = echoed(argv, env)

runs one whose words are for the log: it writes them there itself, as it
runs, so a leg that is cut off shows how far it came (#3175). A leg that
reads the output as it runs takes the context both are built on:

    with started(argv, env, cwd, cap, output) as tool:
        while tool.running():
            ...read what `output` has gained...
            time.sleep(TICK)

AN OUTPUT THE LEG READS IS A FILE, NEVER A PIPE: a process the tool left
behind holds a pipe open, and the leg would wait for that process instead
of ending it. The caller names the file and opens it for itself, so where
it has read to is never where the tool writes. With no file named, the tool
writes to the leg's own output, which nothing here reads.

ON LINUX THE TOOL STARTS IN A SCOPE systemd's user manager delegates (#3211,
belt/limits.py's `scoped`), so that a cap on memory can be set on what runs
in it. The tool is still the leg's own child and its session's leader, in
the directory and the environment it was given. A runner with no user
manager starts no tool: systemd-run says why, and exits 1. Anywhere else
there are no cgroups, and the tool starts bare.

`cap` IS THE CALLER'S TO STATE: a cap on the memory the whole session uses,
and the file that says it ended something (belt/limits.py's Cap), or None
for none. A tool that starts its test programs through a hook states None
and has each of them capped, since only a test program runs mutated code, and
so does gomu, which bounds each itself (#3237); a tool with no such hook has
its session capped (`whole_session`).
"""

import os
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, limits

if TYPE_CHECKING:
    from collections.abc import Generator

# What tells the leg to stop.
STOPS = (signal.SIGTERM, signal.SIGINT)
# How often a session is looked at, in seconds, and how many looks it is
# given to end after each signal: two seconds and the listings' own time
# (0.02 s each among 770 processes, measured), so that both fit inside the
# seven and a half a cancelled job's runner leaves between its interrupt and
# its terminate signal.
TICK = 0.05
GRACE = 40


class Tool(NamedTuple):
    """A started tool, and the stops the leg has been sent since."""

    process: subprocess.Popen[bytes]
    stops: list[int]

    def running(self) -> bool:
        """Whether to go on waiting for the tool.

        Returns:
            True until it has returned or the leg has been told to stop.

        """
        return not self.stops and self.process.poll() is None


@contextmanager
def stops_held() -> Generator[list[int]]:
    """Hold a stop back until the body is done, then exit for it.

    A handler that only takes note cannot cut into the body, so there is
    no moment at which a tool is started and nothing knows of it.

    Yields:
        The stops so far, each its signal's number.

    Raises:
        SystemExit: the leg was told to stop, with the status a shell
            gives a process the first signal ended.

    """
    stops: list[int] = []
    before = {
        number: signal.signal(number, lambda stop, _frame: stops.append(stop))
        for number in STOPS
    }
    try:
        yield stops
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if stops:
        raise SystemExit(128 + stops[0])


def ps(*options: str) -> bytes:
    """Ask `ps`, in a session of its own.

    So a stop sent to the leg's group while the session is being ended
    does not end the asking.

    Returns:
        What it printed.

    """
    return subprocess.check_output(["ps", *options], start_new_session=True)


def members(leader: int) -> list[int]:
    """List the processes of a session, by its leader's id.

    One that has exited and is not reaped is none, nor is one that is
    gone by the time it is asked, or that may not be asked.

    Returns:
        Their ids.

    """
    found = []
    for line in decoded.lines(decoded.load_text(ps("-A", "-o", "pid=,stat="))):
        pid, state = line.split()
        with suppress(ProcessLookupError, PermissionError):
            if not state.startswith("Z") and os.getsid(int(pid)) == leader:
                found.append(int(pid))
    return found


def signalled(pids: list[int], number: int) -> None:
    """Send each process a signal, passing over one that is gone or refuses it.

    A process running as another user, one a test started with `sudo`,
    is not the leg's to signal.
    """
    for pid in pids:
        with suppress(ProcessLookupError, PermissionError):
            os.kill(pid, number)


def left_running(name: str, pids: list[int]) -> None:
    """Write what of a tool's session could not be ended, as one finding."""
    named = []
    for pid in pids:
        # `ps` fails for a process that has gone since it was listed.
        with suppress(subprocess.CalledProcessError):
            command = decoded.shown_text(ps("-o", "command=", "-p", str(pid)))
            named.append(f"{pid} {command.strip()}")
    if named:
        findings.finding("", f"left running after {name}: {', '.join(named)}")


def end(tool: subprocess.Popen[bytes], name: str) -> None:
    """End a tool's session, and say what of it could not be ended.

    Each member is sent a terminate signal, and whatever is left after the
    grace a kill, for a second one: a member can start another between the
    listing and its signal. What is left then is a finding and never a
    raise, which would drop the verdict of a run that has made one, or the
    status of a leg that was told to stop.
    """
    left = members(tool.pid)
    signalled(left, signal.SIGTERM)
    for look in range(2 * GRACE):
        if not left:
            break
        if look >= GRACE:
            signalled(left, signal.SIGKILL)
        time.sleep(TICK)
        left = members(tool.pid)
    left_running(name, left)
    # The tool is the leg's own to reap; what it left is init's.
    if tool.pid not in left:
        tool.wait()


@contextmanager
def started(
    argv: list[str],
    env: dict[str, str],
    cwd: Path | None,
    cap: limits.Cap | None,
    output: Path | None,
) -> Generator[Tool]:
    """Start a tool as the leader of a new session, ended with the block.

    All the session writes goes to `output`, or to the leg's own standard
    output where that is None; a `cwd` of None is the leg's own too.
    `cap` is on the memory all of it uses, or None for none.

    Yields:
        The started tool.

    """
    with (
        stops_held() as stops,
        nullcontext() if output is None else output.open("wb") as written,
    ):
        process = subprocess.Popen(
            limits.scoped(argv, cap) if limits.enforced() else argv,
            stdout=written,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=cwd,
            start_new_session=True,
        )
        try:
            yield Tool(process, stops)
        finally:
            end(process, Path(argv[0]).name)


def in_session(
    argv: list[str], env: dict[str, str], cwd: Path, cap: limits.Cap | None
) -> tuple[int, str]:
    """Run a tool to its end in a session of its own, and end the session.

    Returns:
        The tool's exit status, and all its session wrote, as text to show.

    """
    with tempfile.NamedTemporaryFile() as scratch:
        output = Path(scratch.name)
        with started(argv, env, cwd, cap, output) as tool:
            while tool.running():
                time.sleep(TICK)
        return tool.process.returncode, decoded.shown_text(output.read_bytes())


def echoed(argv: list[str], env: dict[str, str]) -> int:
    """Run a tool to its end in a session of its own, its output the leg's own.

    It runs where the leg does, with no cap.

    Returns:
        The tool's exit status.

    """
    with started(argv, env, None, None, None) as tool:
        while tool.running():
            time.sleep(TICK)
    return tool.process.returncode
