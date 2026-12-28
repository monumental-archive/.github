"""What a mutation run asks of `belt limited`: its caps, and what they ended.

The command (belt/limited.py) is one process of its own, which only Linux
and macOS can run; this is what the legs and belt/session.py call, and it
loads on every platform (#3303).

`each_program` spells the command that starts every test program of a
mutation run, `each_capped` that of a run which learns no CPU time,
`each_timed` that of the gate's own test run, `through` the option that has
cargo start its programs by one of them, `scoped` the one that starts a
session's tool, and `noted` counts the lines either file of ended runs took.

Imported, never run; stdlib only.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING, NamedTuple

from belt import findings
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path

# The most memory one test program can use, in bytes: 2 GiB. Four at it are
# half of a 16 GiB runner (#3164).
CEILING = 2 << 30
# The files of a mutation run's directory of limits that take a line for each
# test program's run a limit ended: the CPU limit, and the memory cap.
ENDED = "ended"
CAPPED = "capped"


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


def each_program(limits: Path, order: Path | None) -> list[str]:
    """Spell what starts each test program of a run that learns its CPU time.

    `limits` keeps the times too. `order` is nextest's configuration of the
    run, or None where another tool starts the tests.

    Returns:
        The belt's command, the program and its arguments left to follow.

    """
    ordering = [] if order is None else ["--order", str(order)]
    return [*each_capped(limits), "--limits", str(limits), *ordering]


def each_timed(times: Path) -> list[str]:
    """Spell what starts each test program of a run that is timed (#3466).

    `times` takes a line for each test that passes. Nothing is capped or
    limited.

    Returns:
        The belt's command, the program and its arguments left to follow.

    """
    return belt("--times", str(times))


def host() -> str:
    """Ask the compiler which platform it is, as cargo names it.

    Returns:
        The host's triple.

    Raises:
        findings.RefusedError: rustc failed, its own words above.

    """
    argv = ["rustc", "--print", "host-tuple"]
    done = subprocess.run(argv, stdout=subprocess.PIPE, text=True)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{' '.join(argv)} exited {done.returncode}", subject="rust"
        )
    return done.stdout.strip()


def through(starting: list[str]) -> str:
    """Spell cargo's option that starts each test program by a command (#3173).

    `starting` is this command, which the program follows. A list of strings
    is written alike in JSON and in TOML, which cargo reads.

    Returns:
        The option, for any cargo command that runs programs.

    """
    return f"--config=target.{host()}.runner={json.dumps(starting)}"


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
