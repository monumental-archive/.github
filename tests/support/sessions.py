"""A tool that leaves processes behind, for the rows on sessions (#3143, #3173).

The tool is a shell that notes the id of each process it starts before it
goes on, so a row reads which are left, and the `session_tree` fixture
(tests/conftest.py) ends by id whatever a failing row leaves. `ready` is a
FIFO, so a tool returns only once its child has set its traps, whatever the
machine's load.

A unit row starts no belt in a child, and the belt is what readies a
session's scope on Linux (#3211), so a leg's unit rows start their tools
`bare`: as anywhere else, with each cap the leg asks for noted, and written to
as if it had ended something where a row says so. A row that starts a real
scope hands its session `reachable`, which refuses by name a machine where no
user manager answers (#4022).
"""

import os
import subprocess
from typing import TYPE_CHECKING

from belt import limits, session
from tests.support import machine

if TYPE_CHECKING:
    import contextlib
    from pathlib import Path

    import pytest

    from tests.support import shared as support
    from tests.support import standins

TREE = """#!/usr/bin/env bash
note() { printf '%s\\n' "$1" >> "${TREE_PIDS}"; }
note "$$"
"""
TWO_SLEEPS = """
sleep 600 > /dev/null 2>&1 & note "$!"
sleep 600 > /dev/null 2>&1 & note "$!"
echo started
"""


class Tree:
    """A tool that starts processes, and which of them are left."""

    def __init__(self, folder: Path, env: support.Env, store: standins.Store) -> None:
        """Plant the pipe its children answer on, and where ids are noted."""
        self.folder = folder
        self.store = store
        self.pids = folder / "pids"
        self.pids.touch()
        ready = folder / "ready"
        os.mkfifo(ready)
        self.env = env(TREE_PIDS=str(self.pids), TREE_READY=str(ready))

    def tool(self, body: str) -> str:
        """Plant the shell that runs a body.

        Returns:
            Its path.

        """
        return str(self.store.plant(self.folder / "tool", TREE + body))

    def left(self) -> list[int]:
        """Read which of the tree's processes are still there.

        Returns:
            Their ids.

        """
        return [pid for pid in map(int, self.pids.read_text().split()) if there(pid)]


def there(pid: int) -> bool:
    """Whether a process is running.

    Returns:
        False once it has ended, reaped or not: an orphan is the machine's
        first process to reap, and one of them takes two seconds (#4022).

    """
    listed = session.ps("-A", "-o", "pid=,stat=").splitlines()
    states = dict(line.split() for line in listed)
    return not states.get(b"%d" % pid, b"Z").startswith(b"Z")


class Caps:
    """The cap each session a row started was given, and what each ended."""

    def __init__(self) -> None:
        """Start with no session, and with caps that end nothing."""
        self.asked: list[limits.Cap | None] = []
        # What each cap's file takes as its session starts.
        self.ended = ""


def bare(monkeypatch: pytest.MonkeyPatch) -> Caps:
    """Start each session's tool as where there are no cgroups.

    Returns:
        The caps the sessions were given.

    """
    caps = Caps()
    started = session.started

    def noting(
        argv: list[str],
        env: dict[str, str],
        cwd: Path | None,
        cap: limits.Cap | None,
        output: Path | None,
    ) -> contextlib.AbstractContextManager[session.Tool]:
        caps.asked.append(cap)
        if cap is not None and caps.ended:
            cap.capped.write_text(caps.ended)
        return started(argv, env, cwd, cap, output)

    monkeypatch.setattr(limits, "enforced", lambda: False)
    monkeypatch.setattr(session, "started", noting)
    return caps


def reachable() -> dict[str, str]:
    """Say where systemd's user manager is, which a cleared environment lost.

    Returns:
        The variable systemd-run reads, as pam_systemd sets it.

    Raises:
        LackingError: a session's tool starts in a scope here, and no user
            manager answers.

    """
    where = {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    if limits.enforced():
        asked = subprocess.run(
            ["systemd-run", "--user", "--scope", "--quiet", "true"],
            env=os.environ | where,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if asked.returncode != 0:
            raise machine.LackingError(
                "no systemd user manager answers, and this row starts a tool in"
                f" a scope of it: {asked.stderr.strip()}"
            )
    return where
