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
scope hands its session `reachable`.
"""

import os
from typing import TYPE_CHECKING

from belt import limited, session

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
    """Whether a process exists.

    Returns:
        True until it is reaped.

    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Caps:
    """The cap each session a row started was given, and what each ended."""

    def __init__(self) -> None:
        """Start with no session, and with caps that end nothing."""
        self.asked: list[limited.Cap | None] = []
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
        cap: limited.Cap | None,
        output: Path | None,
    ) -> contextlib.AbstractContextManager[session.Tool]:
        caps.asked.append(cap)
        if cap is not None and caps.ended:
            cap.capped.write_text(caps.ended)
        return started(argv, env, cwd, cap, output)

    monkeypatch.setattr(limited, "enforced", lambda: False)
    monkeypatch.setattr(session, "started", noting)
    return caps


def reachable() -> dict[str, str]:
    """Say where systemd's user manager is, which a cleared environment lost.

    Returns:
        The variable systemd-run reads, as pam_systemd sets it.

    """
    return {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
