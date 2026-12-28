"""The tools the belt pins `lazy`, and the one way it finds one (#3611).

A tool only some tasks of an environment start is pinned `lazy`, so that
mise does not build it for the others, nor for a task that skips. TOOLS
names each by its command, and a belt command that is about to start one
asks for it here:

    lazy_tools.tool("cargo-fuzz")

mise's documents say a task installs a lazy tool the first time it runs its
command, through mise's shim. Two measurements on 2026.12.20 say why the
command is not run on that word alone:

- where another task of the same `mise run` installs a tool of its own, no
  shim is there, and the command is not found (run 52398496094). So a tool
  that is not there is installed by its name, mise's own way to have one;
- a shim is there where nothing is installed, too, and it runs the tool under
  the environment mise reads from the config, over the one its caller gave: a
  toolchain chosen for one run is lost. So a shim is the tool only where
  `mise which` names its binary, and that binary's directory goes first on
  this process's PATH, where cargo looks for a subcommand's.

Where the tree tracks no file for the tool's environment, no config pins the
tool, and nothing is installed: the refusal names the file (#3589).

Imported, never run: `belt lazy-tool` is belt/lazy_tool.py. Stdlib only.
"""

import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

from belt import findings, mise_config, pinned


class LazyTool(NamedTuple):
    """One tool pinned `lazy`: mise's name for it, and what its install needs."""

    pin: str
    # The environments an install reads, the one that holds the pin last.
    environments: tuple[str, ...]


TOOLS = {
    "cargo-fuzz": LazyTool("cargo:cargo-fuzz", ("rust", "fuzz")),
    "cargo-mutants": LazyTool("cargo:cargo-mutants", ("rust",)),
    "gobco": LazyTool("go:github.com/rillig/gobco", ("go",)),
    "gomu": LazyTool("go:github.com/sivchari/gomu/cmd/gomu", ("go",)),
    "govulncheck": LazyTool("go:golang.org/x/vuln/cmd/govulncheck", ("go",)),
}


def _there(name: str) -> str | None:
    """Look for a tool: its command on PATH, or the binary behind mise's shim.

    Returns:
        The path of what runs, or None where nothing is installed.

    """
    found = shutil.which(name)
    if found is None:
        return None
    try:
        target = Path(found).readlink()
    except OSError:
        return found
    if target.name != "mise":
        return found
    named = pinned.which(name, os.environ)
    binary = named.stdout.strip()
    if named.returncode or not binary:
        return None
    first = str(Path(binary).parent)
    os.environ["PATH"] = os.pathsep.join([first, os.environ["PATH"]])
    return binary


def _spelled(name: str, *, force: bool) -> list[str]:
    """Spell the install of one tool, over the one that is there or not.

    Returns:
        The command.

    """
    return ["mise", "install", *(["--force"] if force else []), TOOLS[name].pin]


def install(name: str, *, force: bool = False) -> None:
    """Have mise install a tool, its own words on stderr.

    `force` builds it again: mise keeps the build it has, whatever toolchain
    made it. Whether it is there now is `tool`'s to say.
    """
    if mise_config.untracked(TOOLS[name].environments[-1]) or not shutil.which("mise"):
        return
    subprocess.run(_spelled(name, force=force))


def remedy(name: str, *, force: bool = False) -> list[str]:
    """Say what installs a tool.

    Returns:
        The install by its name, and the environment's file where the tree has
        none, since the install brings nothing without it (#3589).

    """
    environments = TOOLS[name].environments
    command = " ".join(_spelled(name, force=force))
    return [
        f"  MISE_ENV={','.join(environments)} {command}",
        *mise_config.untracked(environments[-1]),
    ]


def tool(name: str) -> str:
    """Find a tool of TOOLS, and have mise install one that is not there.

    Returns:
        The path of the tool itself, never of mise's shim.

    Raises:
        findings.RefusedError: there is none after the install.

    """
    found = _there(name)
    if found is None:
        install(name)
        found = _there(name)
    if found is None:
        raise findings.RefusedError(
            f"{name} missing — the belt pins it lazy; install it by name:",
            remedy(name),
        )
    return found
