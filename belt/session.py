"""A tool started as the leader of a session, and ended with all it started.

A mutation tool starts compilers and test programs, and a test program
starts what it likes. When the tool returns, or gives one of them up, what
it started can live on, hold a core and hold memory (#3143). So a leg of
the mutation run starts its tool here, and what it ends is the session,
not the process: a terminate signal to its group, and a kill to whatever
is still there after the grace. It is ended when the tool returns, when
the caller's block ends for any reason, and when the leg itself is told
to stop by a terminate signal or an interrupt. A stopped leg exits 128
and the signal's number, as a shell gives it.

    status, said = in_session(argv, env, cwd, data)

runs a tool to its end, and

    status = echoed(argv, env, cwd, data)

does the same with what it says going to this process's standard output as
it is said, so a leg that is cut off shows how far it came (#3175). A leg
that reads the output as it runs takes the context both are built on:

    with started(argv, env, cwd, data, output) as tool:
        while tool.running():
            ...read what `output` has gained...
            time.sleep(TICK)

THE OUTPUT IS A FILE, NEVER A PIPE: a process the tool left behind holds a
pipe open, and the leg would wait for that process instead of ending it.
The caller names the file and opens it for itself, so where it has read to
is never where the tool writes.

`data` IS THE CALLER'S TO STATE: the most data each process of the session
can hold, in bytes, or None for no ceiling (#3173). A figure starts the
tool through `belt limited` (belt/limited.py, whose CEILING it is), and
all the tool starts inherits it. A tool whose compiler does not fit under
one states None and has each test program started that way instead.
"""

import os
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import limited

if TYPE_CHECKING:
    from collections.abc import Generator

# What tells the leg to stop.
STOPS = (signal.SIGTERM, signal.SIGINT)
# How often a session is looked at, in seconds, and how many looks it is
# given to end after a signal: two seconds, well inside the seven and a
# half a cancelled job's runner leaves between its interrupt and its
# terminate signal.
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


def signalled(session: int, number: int) -> bool:
    """Send a signal to every process of a session's group; 0 only asks.

    Returns:
        Whether the group still holds a process.

    """
    try:
        os.killpg(session, number)
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS's answer where all that is left has exited and is not
        # reaped yet; Linux takes the signal.
        return True
    return True


def end(tool: subprocess.Popen[bytes]) -> None:
    """End a tool's session: a terminate signal, and a kill after the grace."""
    for number in (signal.SIGTERM, signal.SIGKILL):
        signalled(tool.pid, number)
        for _ in range(GRACE):
            # The tool is the leg's own to reap; what it left is init's.
            tool.poll()
            if not signalled(tool.pid, 0):
                return
            time.sleep(TICK)


@contextmanager
def started(
    argv: list[str], env: dict[str, str], cwd: Path, data: int | None, output: Path
) -> Generator[Tool]:
    """Start a tool as the leader of a new session, ended with the block.

    All the session writes goes to `output`. `data` is the ceiling on
    what each of its processes can hold, in bytes, or None for none.

    Yields:
        The started tool.

    """
    with stops_held() as stops, output.open("wb") as written:
        process = subprocess.Popen(
            argv if data is None else limited.under(data, argv),
            stdout=written,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=cwd,
            start_new_session=True,
        )
        try:
            yield Tool(process, stops)
        finally:
            end(process)


def in_session(
    argv: list[str], env: dict[str, str], cwd: Path, data: int | None
) -> tuple[int, str]:
    """Run a tool to its end in a session of its own, and end the session.

    Returns:
        The tool's exit status, and all its session wrote.

    """
    with tempfile.NamedTemporaryFile() as scratch:
        output = Path(scratch.name)
        with started(argv, env, cwd, data, output) as tool:
            while tool.running():
                time.sleep(TICK)
        return tool.process.returncode, output.read_text()


def echoed(argv: list[str], env: dict[str, str], cwd: Path, data: int | None) -> int:
    """Run a tool to its end in a session of its own, its output said as it runs.

    What is written before the leg is told to stop is said too.

    Returns:
        The tool's exit status.

    """
    with tempfile.NamedTemporaryFile() as scratch:
        output = Path(scratch.name)
        with output.open(errors="replace") as reading:

            def say() -> None:
                print(reading.read(), end="", flush=True)

            try:
                with started(argv, env, cwd, data, output) as tool:
                    while tool.running():
                        say()
                        time.sleep(TICK)
            finally:
                say()
    return tool.process.returncode
