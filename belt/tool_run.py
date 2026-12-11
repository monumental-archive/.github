"""A tool started on a file list, as `xargs -0` starts it (#2706).

A belt command that hands a tool the tracked files of its kind starts
it here, never through a shell:

    return tool_run.over(["typos", "--force-exclude", "-c", config], files)

The files are split into as many invocations as the system's argument
limit needs, in order, each invocation the command and the most files
that fit. The limit is `ARG_MAX` less the environment the tool
inherits and POSIX's 2048 bytes of headroom, each string counted with
its terminator and its pointer, as the kernel counts them. The tool's
own output passes through, and its own exit statuses decide: the worst
of them is returned, a signal counted as the shell counts it, 128 and
its number. A tool that needs a variable of its own is handed the
environment whole (`env`), and the limit counts that environment.
`xargs` ended 123 when a tool was red; mise and the gate
read only zero or not (#2706, the one change of behaviour B names).
A tool that cannot be started ends it as `xargs` ends it: a tool not
found is xargs' line on standard error and 127, one found but not
executable its line and 126, and no later invocation is made.

No file is no invocation and 0: a tool started with no file argument
walks the directory, and a belt linter lints tracked files only
(#1986). A command skips before it gets here (belt/skipped.py).
"""

import os
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# POSIX's headroom below ARG_MAX, which `xargs` keeps too.
HEADROOM = 2048
# What a string costs the argument area: its terminator and its pointer.
POINTER = 8
# xargs' statuses for a tool it could not start: not found, not executable.
NOT_FOUND = 127
NOT_EXECUTABLE = 126


def cost(word: str) -> int:
    """Count what one argument or environment string costs the limit.

    Returns:
        Its bytes, its terminator and its pointer.

    """
    return len(os.fsencode(word)) + 1 + POINTER


def capacity(env: Mapping[str, str] = os.environ) -> int:
    """Count what an invocation's arguments may cost, in an environment.

    Returns:
        `ARG_MAX`, less every string of `env` and the headroom.

    """
    environment = sum(cost(f"{name}={value}") for name, value in env.items())
    return os.sysconf("SC_ARG_MAX") - environment - HEADROOM


def batches(command: list[str], files: list[str], limit: int) -> list[list[str]]:
    """Split the files into invocations whose arguments fit the limit.

    Each holds at least one file, so a file whose argument alone is past
    the limit is its own invocation, and the system's refusal is its.

    Returns:
        The files of each invocation, in order.

    """
    room = limit - sum(cost(word) for word in command)
    out: list[list[str]] = []
    used = 0
    for name in files:
        if not out or used + cost(name) > room:
            out.append([])
            used = 0
        out[-1].append(name)
        used += cost(name)
    return out


def status(code: int) -> int:
    """Read a finished tool's status as the shell reads it.

    Returns:
        The code, or 128 and the signal's number for a tool a signal ended.

    """
    return code if code >= 0 else 128 - code


def over(
    command: list[str], files: list[str], env: Mapping[str, str] = os.environ
) -> int:
    """Start the tool on the files, in as many invocations as the limit needs.

    Each invocation is given `env`, this process's own unless named.

    Returns:
        The worst status of its invocations; 0 for no file; xargs' 127
        or 126, after its line, for a tool that could not be started.

    """
    worst = 0
    for batch in batches(command, files, capacity(env)):
        sys.stdout.flush()
        try:
            done = subprocess.run([*command, *batch], env=env)
        except FileNotFoundError:
            print(f"xargs: {command[0]}: No such file or directory", file=sys.stderr)
            return NOT_FOUND
        except PermissionError:
            print(f"xargs: {command[0]}: Permission denied", file=sys.stderr)
            return NOT_EXECUTABLE
        worst = max(worst, status(done.returncode))
    return worst
