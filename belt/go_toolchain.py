"""The one reader of a Go binary's build information (#2332).

`go version -m -json <binary>` prints the build information Go embeds
in every binary as one JSON object: `GoVersion`, `Path`, `Main` (the
main module, `{}` when none) and `Settings` (each `Key` and `Value`,
the `Value` left out where it is empty, as a cgo build's `CGO_CFLAGS`
is, #3625), and exits non-zero, saying "not a Go executable", for any
other file. It is read decoded (belt/decoded.py), never by a word's
position in the text report: a binary at a path holding a space printed
`/sp ace/tool: go1.27.4`, and its second word, `ace/tool:`, was read as
the Go it was built with.

Three callers read it: the mutation leg's gomu (belt/mutants_go.py)
and the coverage leg's gobco (belt/coverage_go_branches.py) through
`toolchain`, and the go-binary release's stamp check
(belt/release/check_go_stamps.py) through `build_info`.

THE REAL TOOLCHAIN, NEVER A SHIM: `toolchain` puts `$(go env
GOROOT)/bin` first on the PATH every child is given, and refuses if
`go` resolves anywhere else, and it runs the tool as its binary, never
mise's shim (belt/lazy_tools.py), which would run it under mise's own
environment and put the shims back ahead of the real toolchain (#1356,
#1546).

A TOOL BUILT WITH AN OLDER GO IS REFUSED: gomu reads export data, and
gobco parses source, with the Go it was built with, so an older build
cannot read the newer toolchain's. A binary with no readable build
information (go refuses it, or its `GoVersion` is not a Go release
whole) is refused with one message, never a word of the report as a
version. The belt builds either tool with the repository's own go; a
stale local binary, or one from a cache restored across a Go bump, is
built again once (#3611), and refused by name, with the install that
rebuilds it, where that did not mend it.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import decoded, findings, lazy_tools, pinned, typed_std

if TYPE_CHECKING:
    from pathlib import Path

# A Go release as `go version` spells it: go1.27, go1.27.4, go1.28rc1. Its
# numbers are bounded, so that each is one int() takes.
GO_RELEASE = re.compile(r"go([0-9]{1,9})\.([0-9]{1,9})(?:\.([0-9]{1,9}))?(?!\.?[0-9])")
REBUILD = "rebuild it with the repository's go:"


class GoRefusedError(findings.RefusedError):
    """Go, or a Go tool, cannot run.

    The one refusal, of the kind belt/mutants_go.py's leg tells apart:
    it raises this kind again under the language's name and lets any other
    refusal end the command as it is (#2706).
    """


@dataclass(frozen=True)
class BuildInfo:
    """A binary's build information, as `go version -m -json` gives it."""

    go_version: str
    # The main module's path; "" when the binary carries no module stamp.
    main: str
    # Each setting's first value, by its key; "" where Go left it out.
    settings: dict[str, str]


@dataclass(frozen=True)
class Toolchain:
    """The real go, the tool's binary, and the environment every child is given."""

    go: str
    binary: str
    env: dict[str, str]


@dataclass(frozen=True)
class Ran:
    """How a tool ended, and what it printed."""

    returncode: int
    stdout: str


def run_tool(
    argv: list[str], env: dict[str, str] | None = None, cwd: Path | None = None
) -> Ran:
    """Run a tool, its output read whole and its errors passed through.

    Returns:
        Its status and its output.

    Raises:
        GoRefusedError: it printed what is not text.

    """
    done = subprocess.run(argv, stdout=subprocess.PIPE, env=env, cwd=cwd)
    try:
        printed = decoded.load_text(done.stdout)
    except decoded.UndecodableError as bad:
        raise GoRefusedError(
            f"{pinned.spelled(argv)} did not print text", [str(bad)]
        ) from bad
    return Ran(done.returncode, printed)


def told(go: str, name: str) -> str:
    """Ask go for one value of its environment.

    Returns:
        The value.

    Raises:
        GoRefusedError: go ended red or printed none. A root go does not
            name would leave `/bin/go`, the machine's own.

    """
    argv = [go, "env", name]
    done = run_tool(argv)
    if done.returncode != 0:
        raise GoRefusedError(f"{pinned.spelled(argv)} exited {done.returncode}")
    value = done.stdout.strip()
    if not value:
        raise GoRefusedError(f"{pinned.spelled(argv)} printed nothing")
    return value


def decode(report: bytes) -> BuildInfo | None:
    """Decode `go version -m -json`'s object.

    Returns:
        The build information; None for a report that is not that object.

    """
    try:
        info = decoded.load_json(report)
    except decoded.UndecodableError:
        return None
    if not decoded.is_object(info):
        return None
    go_version = info.get("GoVersion")
    main = info.get("Main", {})
    listed = info.get("Settings", [])
    if not (
        isinstance(go_version, str)
        and decoded.is_object(main)
        and decoded.is_array(listed)
    ):
        return None
    path = main.get("Path", "")
    if not isinstance(path, str):
        return None
    settings: dict[str, str] = {}
    for item in listed:
        match item:
            case {"Key": str(key), "Value": str(value)}:
                settings.setdefault(key, value)
            case {"Key": str(key), **rest} if "Value" not in rest:
                settings.setdefault(key, "")
            case _:
                return None
    return BuildInfo(go_version, path, settings)


def build_info(go: str, binary: str) -> BuildInfo | None:
    """Read a binary's build information with `go version -m -json`.

    `go` is the go that reads it, by its path.

    Returns:
        The build information; None when go printed what does not decode.

    Raises:
        findings.RefusedError: go exited non-zero, its own words on
            stderr above, with its status.

    """
    argv = [go, "version", "-m", "-json", binary]
    done = subprocess.run(argv, stdout=subprocess.PIPE)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(argv)} exited {done.returncode}", status=done.returncode
        )
    return decode(done.stdout)


def release(spelled: str) -> tuple[int, int, int] | None:
    """Read a Go release from `go version`'s spelling.

    Returns:
        (major, minor, patch), a missing patch as 0; None when unreadable.

    """
    found = GO_RELEASE.match(spelled)
    if not found:
        return None
    major, minor = typed_std.required(found, 1), typed_std.required(found, 2)
    patch = typed_std.group(found, 3)
    return int(major), int(minor), int(patch or 0)


def older(built: str, running: str) -> bool:
    """Whether a tool's build Go cannot read the running Go's output.

    Returns:
        True when `built` is unreadable or an earlier release than
        `running`; False when equal or later.

    """
    have, need = release(built), release(running)
    return have is None or (need is not None and have < need)


def unfit(go: str, tool: str, running: str) -> str | None:
    """Say why a tool cannot read what the running go writes.

    Returns:
        The words, up to the remedy; None for a build as new as `running`.

    """
    try:
        info = build_info(go, tool)
    except findings.RefusedError:
        info = None
    if info is None or not GO_RELEASE.fullmatch(info.go_version):
        return f"{tool} carries no Go build information —"
    built = info.go_version
    if older(built, running):
        than = f"older than the {running} it runs under"
        return f"{tool} was built with {built}, {than} —"
    return None


def lazily(name: str) -> str:
    """Have the belt's tool, by belt/lazy_tools.py.

    Returns:
        The path of its binary.

    Raises:
        GoRefusedError: it cannot be had.

    """
    try:
        return lazy_tools.tool(name)
    except findings.RefusedError as refused:
        raise GoRefusedError(str(refused), refused.detail) from refused


def toolchain(name: str) -> Toolchain:
    """Have a Go tool and the real go, and refuse a tool go cannot feed.

    `name` is the tool's command, one of `lazy_tools.TOOLS`. One the running
    go cannot feed is built again, once: mise keeps the build it has
    whatever Go made it, and a cache restored across a Go bump holds the
    older's (#3611). A go the repository does not pin is belt/pinned.py's
    refusal.

    Returns:
        The real go, the tool's binary, and the environment with the
        toolchain first.

    Raises:
        GoRefusedError: the tool cannot be had, go does not say its root
            or its version, go resolves to anything but the toolchain's
            own, or the tool, built again, carries no
            readable build information or was built with an older Go.

    """
    first = pinned.toolchain("go")
    tool = lazily(name)
    goroot = told(first, "GOROOT")
    go = f"{goroot}/bin/go"
    path = f"{goroot}/bin{os.pathsep}{os.environ.get('PATH', '')}"  # pragma: no mutate -- the default is read only when PATH is unset and mise was found on CS_PATH, which no test can plant, and {goroot}/bin stays first whatever follows
    env = os.environ | {"PATH": path}
    resolved = shutil.which("go", path=path)
    if resolved != go:
        raise GoRefusedError(f"go resolves to {resolved}, not {go}")
    running = told(go, "GOVERSION")
    if unfit(go, tool, running):
        lazy_tools.install(name, force=True)
        tool = lazily(name)
    if why := unfit(go, tool, running):
        raise GoRefusedError(why, [REBUILD, *lazy_tools.remedy(name, force=True)])
    return Toolchain(go, tool, env)
