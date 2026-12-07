"""The one reader of a Go binary's build information (#2332).

`go version -m -json <binary>` prints the build information Go embeds
in every binary as one JSON object: `GoVersion`, `Path`, `Main` (the
main module, `{}` when none) and `Settings` (each `Key` and `Value`),
and exits non-zero, saying "not a Go executable", for any other file.
It is read decoded (belt/decoded.py), never by a word's position in
the text report: a binary at a path holding a space printed `/sp
ace/tool: go1.27.4`, and its second word, `ace/tool:`, was read as the
Go it was built with.

Three callers read it: the mutation leg's gomu (belt/mutants_go.py)
and the coverage leg's gobco (belt/coverage_go_branches.py) through
`toolchain`, and the go-binary release's stamp check
(belt/release/check_go_stamps.py) through `build_info`.

THE REAL TOOLCHAIN, NEVER A SHIM: `toolchain` puts `$(go env
GOROOT)/bin` first on the PATH every child is given, and refuses if
`go` resolves anywhere else, and it runs the tool as its binary, never
mise's shim, which would run it under mise's own environment and put
the shims back ahead of the real toolchain (#1356, #1546).

A TOOL BUILT WITH AN OLDER GO IS REFUSED: gomu reads export data, and
gobco parses source, with the Go it was built with, so an older build
cannot read the newer toolchain's. A binary with no readable build
information (go refuses it, or its `GoVersion` is not a Go release
whole) is refused with one message, never a word of the report as a
version. The belt builds either tool with the repository's own go; a
stale local binary or a cache restored across a Go bump is refused by
name, with the install that rebuilds it.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from belt import decoded, typed_std

# A Go release as `go version` spells it: go1.27, go1.27.4, go1.28rc1.
GO_RELEASE = re.compile(r"go(\d+)\.(\d+)(?:\.(\d+))?")
REBUILD = "rebuild it with the repository's go:"


class RefusedError(Exception):
    """A Go tool cannot run: its finding's message and detail."""

    def __init__(self, message: str, detail: list[str] | None = None) -> None:
        """Hold the finding."""
        super().__init__(message)
        self.message = message
        self.detail = detail or []


class NoBuildInfoError(Exception):
    """go read no build information from a binary."""

    def __init__(self, status: int) -> None:
        """Keep go's exit status: 0 when it printed what does not decode."""
        super().__init__(status)
        self.status = status


@dataclass(frozen=True)
class BuildInfo:
    """A binary's build information, as `go version -m -json` gives it."""

    go_version: str
    # The main module's path; "" when the binary carries no module stamp.
    main: str
    # Each setting's first value, by its key.
    settings: dict[str, str]


@dataclass(frozen=True)
class Toolchain:
    """The real go, the tool's binary, and the environment every child is given."""

    go: str
    binary: str
    env: dict[str, str]


def run_tool(
    argv: list[str], env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a tool, its output read whole and its errors passed through.

    Returns:
        The finished process.

    """
    return subprocess.run(argv, stdout=subprocess.PIPE, text=True, env=env, cwd=cwd)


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
            case _:
                return None
    return BuildInfo(go_version, path, settings)


def build_info(binary: str, env: dict[str, str] | None = None) -> BuildInfo:
    """Read a binary's build information with `go version -m -json`.

    `env` is the environment go runs in; its PATH says which go that is.

    Returns:
        The build information.

    Raises:
        NoBuildInfoError: go exited non-zero, or printed what does not
            decode.

    """
    done = subprocess.run(
        ["go", "version", "-m", "-json", binary], stdout=subprocess.PIPE, env=env
    )
    if done.returncode != 0:
        raise NoBuildInfoError(done.returncode)
    info = decode(done.stdout)
    if info is None:
        raise NoBuildInfoError(0)
    return info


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


def binary(found: str, name: str) -> str:
    """Resolve a Go tool to its binary where it is mise's shim.

    Returns:
        The binary's path.

    Raises:
        RefusedError: it is a shim, and mise names no binary.

    """
    try:
        target = Path(found).readlink()
    except OSError:
        return found
    if target.name != "mise":
        return found
    done = run_tool([str(Path(found).parent / target), "which", name])
    named = done.stdout.strip()
    if done.returncode != 0 or not named:
        msg = f"{name} resolves to a mise shim and `mise which {name}` names no binary"
        raise RefusedError(msg)
    return named


def built_with(tool: str, pin: str, env: dict[str, str]) -> str:
    """Read the Go a tool's binary was built with.

    Returns:
        Its `GoVersion`, a Go release whole.

    Raises:
        RefusedError: the binary carries no readable build information.

    """
    try:
        version = build_info(tool, env).go_version
    except NoBuildInfoError:
        pass
    else:
        if GO_RELEASE.fullmatch(version):
            return version
    msg = f"{tool} carries no Go build information — {REBUILD}"
    raise RefusedError(msg, [f"  mise install {pin}"])


def toolchain(name: str, pin: str, needed: str) -> Toolchain:
    """Find a Go tool and the real go, and refuse a tool go cannot feed.

    `name` is the tool's command, `pin` its mise pin, and `needed` says
    why go is needed, for the message when it is missing.

    Returns:
        The real go, the tool's binary, and the environment with the
        toolchain first.

    Raises:
        RefusedError: go or the tool is missing, go resolves to anything
            but the toolchain's own, or the tool carries no readable
            build information or was built with an older Go.

    """
    first = shutil.which("go")
    if first is None:
        msg = f"{needed} but go missing — pin go in mise.toml"
        raise RefusedError(msg)
    found = shutil.which(name)
    if found is None:
        msg = f"{name} missing — the belt pins it lazy; install it by name:"
        raise RefusedError(msg, [f"  mise install {pin}"])
    tool = binary(found, name)
    goroot = run_tool([first, "env", "GOROOT"]).stdout.strip()
    go = f"{goroot}/bin/go"
    path = f"{goroot}/bin{os.pathsep}{os.environ.get('PATH', '')}"  # pragma: no mutate -- the default is read only when PATH is unset and go was found on CS_PATH, which no test can plant, and {goroot}/bin stays first whatever follows
    env = os.environ | {"PATH": path}
    resolved = shutil.which("go", path=path)
    if resolved != go:
        msg = f"go resolves to {resolved}, not {go}"
        raise RefusedError(msg)
    built = built_with(tool, pin, env)
    running = run_tool([go, "env", "GOVERSION"]).stdout.strip()
    if older(built, running):
        msg = f"{tool} was built with {built}, older than the {running} it runs under —"
        raise RefusedError(msg, [REBUILD, f"  mise install {pin}"])
    return Toolchain(go, tool, env)
