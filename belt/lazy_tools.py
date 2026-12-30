"""The tools the belt pins `lazy`, and the one way it finds one (#3611).

A tool only some tasks of an environment start is pinned `lazy`, so that
mise does not build it for the others, nor for a task that skips. TOOLS
names each by its command, and a belt command that is about to start one
asks for it here:

    lazy_tools.tool("cargo-fuzz")

mise installs a lazy tool the first time a task runs its command, through
mise's shim. The shim is there where nothing is installed, and it runs the
tool under the environment mise reads from the config, over the one its
caller gave: a toolchain chosen for one run is lost (measured on 2026.12.20).
So a shim is started for one thing, the tool's own version command, which has
mise install it. What a caller is given is the binary `mise which` names, and
that binary's directory goes first on this process's PATH, where cargo looks
for a subcommand's.

Where the tree tracks no file for the tool's environment, no config pins the
tool, and there is none to start: the refusal names the file (#3589).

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
    # What has the command print its version, and do nothing else.
    version: tuple[str, ...]


TOOLS = {
    "cargo-fuzz": LazyTool("cargo:cargo-fuzz", ("rust", "fuzz"), ("--version",)),
    # cargo starts a subcommand with its name first, and it reads no other form.
    "cargo-mutants": LazyTool(
        "cargo:cargo-mutants", ("rust",), ("mutants", "--version")
    ),
    "gobco": LazyTool("go:github.com/rillig/gobco", ("go",), ("-version",)),
    "gomu": LazyTool("go:github.com/sivchari/gomu/cmd/gomu", ("go",), ("version",)),
    "govulncheck": LazyTool(
        "go:golang.org/x/vuln/cmd/govulncheck", ("go",), ("-version",)
    ),
}


def _is_shim(command: str) -> bool:
    """Say whether a command is mise's shim, a link to mise itself.

    Returns:
        True where it is.

    """
    try:
        return Path(command).readlink().name == "mise"
    except OSError:
        return False


def _binary(name: str) -> str:
    """Ask mise for the binary behind a tool's shim.

    Returns:
        Its path; "" where nothing is installed.

    """
    return pinned.path_of(pinned.which(name, os.environ))


def _started(name: str, shim: str) -> str:
    """Have mise install a tool by its shim's first start, its words on stderr.

    Returns:
        The path of its binary; "" where the start brought none.

    """
    subprocess.run([shim, *TOOLS[name].version], stdout=subprocess.DEVNULL)
    return _binary(name)


def _spelled(name: str, *, force: bool) -> list[str]:
    """Spell the install of one tool, over the one that is there or not.

    Returns:
        The command.

    """
    return ["mise", "install", *(["--force"] if force else []), TOOLS[name].pin]


def rebuild(name: str) -> None:
    """Have mise build a tool again, its own words on stderr.

    mise keeps the build it has, whatever toolchain made it. Whether the
    tool is there after is `tool`'s to say.
    """
    if not mise_config.untracked(TOOLS[name].environments[-1]):
        subprocess.run(_spelled(name, force=True))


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
    """Find a tool of TOOLS, started once where mise has yet to install it.

    Returns:
        The path of the tool itself, never of mise's shim.

    Raises:
        findings.RefusedError: there is none, or none after the start.

    """
    found = shutil.which(name)
    if found and not _is_shim(found):
        return found
    binary = found and (_binary(name) or _started(name, found))
    if not binary:
        raise findings.RefusedError(
            f"{name} missing — the belt pins it lazy; install it by name:",
            remedy(name),
        )
    first = str(Path(binary).parent)
    os.environ["PATH"] = os.pathsep.join([first, os.environ["PATH"]])
    return binary
