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
caller reading its status read a broken mise as "no such task". The
question is put to the repository's own config (`own`), in the gate too,
where a belt task runs under another that holds none of the repository's
tasks (`held`, belt/gate_config.py, #3550). Here a
mise that cannot answer, or answers with something that is not a task
listing, is refused (`findings.RefusedError`, #2706), never an empty
mapping; a caller that keeps a finding of its own catches it, and every
other caller ends red, the launcher writing it.

The module starts no process but mise.
"""

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings

if TYPE_CHECKING:
    from collections.abc import Mapping

# The query as a person types it, in every message.
SPELLED = "mise tasks ls --hidden --json"

# One task, as mise lists it.
type Task = dict[str, object]


# What names the checkout, in the gate alone.
CHECKOUT = "ORG_GATE_CHECKOUT"
TRUSTED = "MISE_TRUSTED_CONFIG_PATHS"


def held(directory: Path, checkout: Path) -> dict[str, str]:
    """Name what holds a mise to the gate's config, in `directory` (#3550).

    Returns:
        Each variable and its value.

    """
    return {
        "MISE_CONFIG_DIR": str(directory),
        TRUSTED: str(directory),
        "MISE_IGNORED_CONFIG_PATHS": str(checkout),
        "MISE_TASK_DISABLE_PATHS": str(checkout),
        "MISE_CEILING_PATHS": str(checkout),
        "MISE_AUTO_ENV": "true",
        CHECKOUT: str(checkout),
    }


def own(env: Mapping[str, str]) -> dict[str, str]:
    """Give the environment a mise reads the repository's own config in.

    Returns:
        `env`, and in the gate without what `held` names, the checkout
        trusted in its place.

    """
    checkout = env.get(CHECKOUT)
    if checkout is None:
        return dict(env)
    names = held(Path(), Path())
    return {k: v for k, v in env.items() if k not in names} | {TRUSTED: checkout}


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
            with its own words.

    """
    try:
        done = subprocess.run(
            ["mise", "tasks", "ls", "--hidden", "--json"],
            cwd=cwd,
            env=own(os.environ if env is None else env),
            capture_output=True,
        )
    except FileNotFoundError as err:
        raise findings.RefusedError(
            f"mise is not on PATH, so '{SPELLED}' cannot say which tasks exist"
        ) from err
    if done.returncode:
        failed = f"'{SPELLED}' failed (exit {done.returncode})"
        said = os.fsdecode(done.stderr).strip()
        raise findings.RefusedError(f"{failed}: {said}" if said else failed)
    return decode(done.stdout)
