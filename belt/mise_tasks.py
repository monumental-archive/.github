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
listing, raises `MiseUnanswerableError`, never an empty mapping; a
caller that keeps a finding of its own catches it, and every other
caller ends red.

The module starts no process but mise, so importing it charges a gate
task no other tool (tests/repo/test_gate_tools.py). Stdlib only, besides
belt/decoded.py.
"""

import os
import subprocess
from typing import TYPE_CHECKING

from belt import decoded

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

# The query as a person types it, in every message.
SPELLED = "mise tasks ls --hidden --json"

# One task, as mise lists it.
type Task = dict[str, object]


class MiseUnanswerableError(RuntimeError):
    """mise could not say which tasks the tree defines."""


def decode(listing: bytes) -> dict[str, Task]:
    """Read mise's task listing.

    Returns:
        Every task by name.

    Raises:
        MiseUnanswerableError: the listing is not an array of tasks,
            each named.

    """
    try:
        entries = decoded.as_array(decoded.load_json(listing), SPELLED)
        listed = [decoded.as_object(entry, "a task") for entry in entries]
        return {decoded.as_str(t.get("name"), "a task's name"): t for t in listed}
    except decoded.UndecodableError as err:
        msg = f"'{SPELLED}' printed no task listing: {err}"
        raise MiseUnanswerableError(msg) from err


def tasks(
    *, cwd: Path | None = None, env: Mapping[str, str] | None = None
) -> dict[str, Task]:
    """Ask mise for every task the tree defines.

    Returns:
        Every task by name, hidden ones included.

    Raises:
        MiseUnanswerableError: mise is not on PATH, or exited non-zero,
            with its own words.

    """
    try:
        done = subprocess.run(
            ["mise", "tasks", "ls", "--hidden", "--json"],
            cwd=cwd,
            env=env,
            capture_output=True,
        )
    except FileNotFoundError as err:
        msg = f"mise is not on PATH, so '{SPELLED}' cannot say which tasks exist"
        raise MiseUnanswerableError(msg) from err
    if done.returncode:
        said = os.fsdecode(done.stderr).strip()
        msg = f"'{SPELLED}' failed (exit {done.returncode})"
        raise MiseUnanswerableError(f"{msg}: {said}" if said else msg)
    return decode(done.stdout)
