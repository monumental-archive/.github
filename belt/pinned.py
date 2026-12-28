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
one finding, naming the tool and the fix. A tool of an environment is refused
before PATH is looked at where the tree tracks no `mise.<env>.toml` for it: a
runner's image would give the gate a copy, and a clone has none (#3589). A
tool the belt does not pin (git, cargo, docker, curl) is started by its bare
name.

Imported, never run; stdlib only.
"""

import os
import shutil
from pathlib import Path

from belt import findings, mise_config, tracked

FIX = "take the canon action in the job, or run the tree's install (`mise install`)"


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
        findings.RefusedError: the tree tracks no file for `environment`,
            PATH holds no such tool, or the one it gives is not inside mise's
            installs directory.

    """
    config = f"mise.{environment}.toml"
    if environment and not tracked.has(config):
        raise findings.RefusedError(
            f"{name} is pinned in {config}, and the tree tracks none",
            mise_config.lacking(),
        )
    fix = f"run `MISE_ENV={environment} mise install`" if environment else FIX
    found = shutil.which(name)
    if found is None:
        raise findings.RefusedError(f"{name} is not on PATH", [fix])
    installs = installs_dir()
    if not Path(found).resolve().is_relative_to(installs.resolve()):
        raise findings.RefusedError(
            f"{found} is not the belt's {name}: it is outside {installs}",
            [fix],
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
