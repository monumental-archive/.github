"""The one place the belt asks mise which tasks a tree defines (#2360).

    mise tasks ls --hidden --json

`tasks()` runs that once and returns every task by name, hidden
ones included, each as mise's own object: `name`, `depends`,
`depends_post`, `run`, `file`, `hide`, `source`, `dir`, `env` and the
rest. "Is there a `test` task" is `"test" in tasks`; one task's
definition is `tasks[name]`; the listing `mise tasks ls` shows without
`--hidden` is the entries whose `hide` is false.

There is no second query: `mise tasks info <name>` exits 1 both for a
task that does not exist and for a mise that could not answer, so a
caller reading its status read a broken mise as "no such task". Here a
mise that cannot answer, or answers with something that is not a task
listing, is refused (`findings.RefusedError`, #2706), never an empty
mapping; a caller that keeps a finding of its own catches it, and every
other caller ends red, the launcher writing it.

The module starts no process but mise.
"""

import os
import subprocess
from typing import TYPE_CHECKING

from belt import decoded, findings, tool_run

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

# The query as a person types it, in every message.
SPELLED = "mise tasks ls --hidden --json"

# One task, as mise lists it.
type Task = dict[str, object]


def decode(listing: bytes) -> dict[str, Task]:
    """Read mise's task listing.

    Returns:
        Every task by name.

    Raises:
        findings.RefusedError: the listing is not an array of tasks,
            each named.

    """
    try:
        entries = decoded.as_array(decoded.load_json(listing), SPELLED)
        listed = [decoded.as_object(entry, "a task") for entry in entries]
        return {decoded.as_str(t.get("name"), "a task's name"): t for t in listed}
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"'{SPELLED}' printed no task listing: {err}"
        ) from err


def tasks(
    *, cwd: Path | None = None, env: Mapping[str, str] | None = None
) -> dict[str, Task]:
    """Ask mise for every task the tree defines.

    Returns:
        Every task by name, hidden ones included.

    Raises:
        findings.RefusedError: mise is not on PATH, or exited non-zero,
            with its own words. One that is there and cannot be started is
            `tool_run.unstarted`'s.

    """
    try:
        done = subprocess.run(
            ["mise", "tasks", "ls", "--hidden", "--json"],
            cwd=cwd,
            env=env,
            capture_output=True,
        )
    except FileNotFoundError as err:
        raise findings.RefusedError(
            f"mise is not on PATH, so '{SPELLED}' cannot say which tasks exist"
        ) from err
    except OSError as err:
        tool_run.unstarted(err, "mise")
    if done.returncode:
        failed = f"'{SPELLED}' failed (exit {done.returncode})"
        said = os.fsdecode(done.stderr).strip()
        raise findings.RefusedError(f"{failed}: {said}" if said else failed)
    return decode(done.stdout)
