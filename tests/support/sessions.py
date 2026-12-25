"""A tool that leaves processes behind, for the rows on sessions (#3143, #3173).

The tool is a shell that notes the id of each process it starts before it
goes on, so a row reads which are left, and the `session_tree` fixture
(tests/conftest.py) ends by id whatever a failing row leaves. `ready` is a
FIFO, so a tool returns only once its child has set its traps, whatever the
machine's load.
"""

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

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

    def __init__(self, folder: Path, env: support.Env) -> None:
        """Plant the pipe its children answer on, and where ids are noted."""
        self.folder = folder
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
        tool = self.folder / "tool"
        tool.write_text(TREE + body)
        tool.chmod(0o755)
        return str(tool)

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
