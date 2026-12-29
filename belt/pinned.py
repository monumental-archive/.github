"""The one way the belt finds a tool it pins, and a toolchain a repository does.

A TOOL THE BELT PINS (#3544, #3583). A command that starts `gh`, `yq`, `jq` or
`stele`, or a tool of the `pypi` environment, names it through `tool`:

    subprocess.run([pinned.tool("gh"), "api", endpoint])
    tool_run.run([pinned.tool("reuse", "pypi"), "lint"])

The tool is the copy PATH gives, wherever it is, and one PATH does not
give is refused. A runner's image ships some of them too, and which copy
comes first is mise's to settle: it puts what the canon action and a task's
environments install ahead of the image's. mise runs a task on the base
alone, and says nothing, where the tree has no file for the environment the
task names (#3460), and then an image's copy is the only one. So a tool of an
environment is refused before PATH is looked at where the tree tracks no file
for it, and the refusal names that file (#3589).

A TOOLCHAIN THE REPOSITORY PINS (#3568). A command that starts `cargo`,
`rustc`, `rustup`, `go`, `node` or `npm`, or a program one of them runs,
names it through `toolchain`:

    subprocess.run([pinned.toolchain("cargo"), "fetch", "--locked"])

An image ships a `cargo`, a `go` and a `node` as well, and a repository
may pin none, so the first on PATH is not enough here. It is the path mise
gives for the command under the config where the belt runs. mise answers
only with a tool that config names and that is installed, never with
another copy on PATH. The real path decides nothing here: mise installs
Rust through rustup, so a pinned `cargo` is the same file as the image's,
told apart by the RUSTUP_TOOLCHAIN mise sets for the task.

A job that holds an identity starts mise in the belt's own tree alone,
under a pin the step hands it (#3459), and no config there names a
toolchain. A command of such a step hands that pin on, and mise is asked
in that tree for what the pin provides:

    pinned.toolchain("cargo", "rust@1.99.1")

Either one not found ends the command as the one finding, naming the
command and the fix. Everything else (git, docker, curl) is started by
its bare name: no repository pins it, and the machine's is the one
meant.

Imported, never run; stdlib only.
"""

import functools
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, mise_config, tool_run
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

FIX = "take the canon action in the job, or run the tree's install (`mise install`)"
# The commands of the toolchains a repository pins.
TOOLCHAINS = frozenset({
    "cargo",
    "go",
    "gofmt",
    "node",
    "npm",
    "npx",
    "rustc",
    "rustup",
})
# What makes mise name a toolchain: the pin, and in the gate the line that
# has a belt task run under the repository's own config (#3550).
PIN = (
    "pin its toolchain in this repository's mise config, and install it",
    f"a belt task that starts a toolchain says `{mise_config.TOOLCHAIN}` in its file",
)


def tool(name: str, environment: str = "") -> str:
    """Find a tool the belt pins, in `environment` or the base.

    Returns:
        Its path, as PATH gives it.

    Raises:
        findings.RefusedError: the tree tracks no file for `environment`, or
            PATH holds no such tool.

    """
    if environment and (untracked := mise_config.untracked(environment)):
        raise findings.RefusedError(
            f"{name} is of the {environment} environment, which this tree lacks",
            untracked,
        )
    found = shutil.which(name)
    if found is None:
        fix = f"run `MISE_ENV={environment} mise install`" if environment else FIX
        raise findings.RefusedError(f"{name} is not on PATH", [fix])
    return found


def which(
    command: str, env: Mapping[str, str], *at: str, pin: str = ""
) -> subprocess.CompletedProcess[bytes]:
    """Ask mise for a command, in `env`.

    `at` is mise's own flags, and `pin` the one tool asked of.

    Returns:
        mise's finished answer, for `path_of`: the path, or its own words.

    Raises:
        findings.RefusedError: there is no mise to ask; one that cannot be
            started is `tool_run.unstarted`'s refusal.

    """
    asked = ["mise", *at, "which", command]
    if pin:
        asked += ["--tool", pin]
    try:
        return subprocess.run(
            asked, capture_output=True, env={**env, "NO_COLOR": "1"}
        )
    except FileNotFoundError as err:
        raise findings.RefusedError(
            f"mise is not on PATH, so nothing names this repository's {command}"
        ) from err
    except OSError as err:
        tool_run.unstarted(err, "mise")


def path_of(answer: subprocess.CompletedProcess[bytes]) -> str:
    """Read the path mise named, from `which`'s answer.

    Returns:
        The path; "" where mise named none.

    Raises:
        UndecodableError: it is no path; the subject is mise.

    """
    if answer.returncode:
        return ""
    try:
        path = decoded.load_text(answer.stdout).strip()
        return path and str(decoded.as_path(path, "what it names"))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject="mise") from err


def words_of(answer: subprocess.CompletedProcess[bytes]) -> list[str]:
    """Read what mise said of a command it named no path for.

    Returns:
        Its lines.

    """
    return decoded.shown_text(answer.stderr).splitlines()


def unpinned(
    command: str, answer: subprocess.CompletedProcess[bytes]
) -> tuple[str, list[str]]:
    """Word the refusal of a command no config pins.

    Returns:
        Its message, and its detail: mise's own words, then the fixes.

    """
    said = f"mise names no {command} that this repository pins"
    return said, [*words_of(answer), *PIN]


def named(command: str, pin: str = "") -> str:
    """Ask mise for a command of a toolchain the repository pins.

    `pin` is the one a step hands over, as `rust@1.99.1`; without it, the
    config where the belt runs names the toolchain.

    Returns:
        Its path, as mise gives it.

    Raises:
        findings.RefusedError: mise names none, its own words in the
            detail; no mise to ask is `which`'s.

    """
    if not pin:
        answer = which(command, os.environ)
        if path := path_of(answer):
            return path
        raise findings.RefusedError(*unpinned(command, answer))
    answer = which(command, os.environ, "-C", str(ROOT), pin=pin)
    if path := path_of(answer):
        return path
    raise findings.RefusedError(
        f"mise names no {command} that {pin} provides", words_of(answer)
    )


# `named`, asked once for each command of a pin in a process.
toolchain = functools.cache(named)


def held(command: str, tree: Path, env: Mapping[str, str], label: str) -> None:
    """Hold another tree to pinning a command that its own mise will start.

    For a command run by `mise -C <tree> exec`, which starts another copy on
    PATH where the tree's config names none. `env` is the one that is started
    in. Asked each time: every tree has pins of its own.

    Raises:
        findings.RefusedError: the tree pins none, on `label`.

    """
    if command not in TOOLCHAINS:
        return
    answer = which(command, env, "-C", str(tree))
    if not path_of(answer):
        raise findings.RefusedError(*unpinned(command, answer), subject=label)


def resolved(argv: list[str]) -> list[str]:
    """Put a command a repository's task wrote on the toolchain it pins.

    Returns:
        The command, its program the path `toolchain` gives where it is
        one of TOOLCHAINS; any other as it is.

    """
    program, *arguments = argv
    return [toolchain(program), *arguments] if program in TOOLCHAINS else argv


def spelled(argv: Sequence[str]) -> str:
    """Spell a command for a message: its program by name, not by its path.

    Returns:
        The command, as a person types it.

    """
    return " ".join([Path(argv[0]).name, *argv[1:]])


def missing(
    name: str, find: Callable[[str], str] = tool
) -> list[findings.RefusedError]:
    """Collect a tool's refusal, for a command that says every one at once.

    `find` is `tool`, or `toolchain` for one the repository pins.

    Returns:
        The refusal `find` ends in, or nothing where the tool is there.

    """
    try:
        find(name)
    except findings.RefusedError as refused:
        return [refused]
    return []
