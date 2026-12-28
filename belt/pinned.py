"""The one way the belt finds a tool it pins (#3544).

A runner's image ships a `gh`, a `yq` and a `jq` of its own, and a
machine may hold any copy, so the first one on PATH is the belt's pin
only where the belt's install put it there. A command that starts
`gh`, `yq`, `jq` or `stele`, or a tool of the `pypi` environment, which
an image ships too, names it through here:

    subprocess.run([pinned.tool("gh"), "api", endpoint])
    tool_run.run([pinned.tool("reuse", "pypi"), "lint"])

The tool is the copy PATH gives, and it is refused unless its real path
is inside mise's installs directory, where every install of the belt's
pins is. The data directory around it is not enough: a shim there is a
link to mise, which runs another copy on PATH where no config names the
tool. A tool found elsewhere, and one not found, end the command as the
one finding, naming the tool and the fix. mise runs a task on the base alone,
and says nothing, where the tree has no file for the environment the task
names (#3460), so the fix for a tool of one names that file (#3580). A
tool the belt does not pin (git, cargo, docker, curl) is started by its
bare name.

Imported, never run; stdlib only.
"""

import os
import shutil
from pathlib import Path

from belt import findings

FIX = "take the canon action in the job, or run the tree's install (`mise install`)"


def fix(environment: str) -> str:
    """Say how a tool the belt pins gets here.

    Returns:
        FIX for a tool of the base, whose `environment` is ""; for one of
        an environment, the file that holds it and that file's install.

    """
    if not environment:
        return FIX
    return (
        f"mise.{environment}.toml holds it: track that file, as the scaffold has"
        f" it, and its lock, and run `MISE_ENV={environment} mise install`"
    )


def data_dir() -> Path:
    """Name mise's data directory, as mise resolves it.

    Returns:
        `MISE_DATA_DIR`; where it is not set, `mise` under
        `XDG_DATA_HOME`, by default `~/.local/share`.

    """
    if stated := os.environ.get("MISE_DATA_DIR"):
        return Path(stated)
    if shared := os.environ.get("XDG_DATA_HOME"):
        return Path(shared) / "mise"
    return Path.home() / ".local" / "share" / "mise"


def installs_dir() -> Path:
    """Name the directory mise installs tools in, as mise resolves it.

    Returns:
        `MISE_INSTALLS_DIR`; where it is not set, `installs` in the data
        directory.

    """
    if stated := os.environ.get("MISE_INSTALLS_DIR"):
        return Path(stated)
    return data_dir() / "installs"


def tool(name: str, environment: str = "") -> str:
    """Find the belt's own install of a tool it pins, in `environment` or the base.

    Returns:
        Its path, as PATH gives it.

    Raises:
        findings.RefusedError: PATH holds none, or the one it gives is
            not inside mise's installs directory.

    """
    found = shutil.which(name)
    if found is None:
        raise findings.RefusedError(f"{name} is not on PATH", [fix(environment)])
    installs = installs_dir()
    if not Path(found).resolve().is_relative_to(installs.resolve()):
        raise findings.RefusedError(
            f"{found} is not the belt's {name}: it is outside {installs}",
            [fix(environment)],
        )
    return found


def missing(name: str) -> list[findings.RefusedError]:
    """Collect a tool's refusal, for a command that says every one at once.

    Returns:
        The refusal `tool` ends in, or nothing where the tool is there.

    """
    try:
        tool(name)
    except findings.RefusedError as refused:
        return [refused]
    return []
