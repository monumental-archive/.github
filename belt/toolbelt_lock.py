"""Report tools a mise config pins that its lock has no entry for.

Renovate can bump a version line but cannot always refresh the lock:
`mise lock` is an unsafe execution, and `allowedUnsafeExecutions` is a
self-hosted-only setting the hosted App does not offer. A pin that moves
while its checksums stay behind is what this catches, and it fails the
pull request rather than installing something unverified. The gate's
`MISE_LOCKED=1` catches it only for a tool the gate installs; a tool
only an audit or a release leg installs would fail there, after the
merge.

Usage:

    belt toolbelt-lock

The config is the first of mise/config.toml, mise.toml and .mise.toml
git tracks in the working directory, and the lock the mise.lock beside
it; neither tracked is a skip, said so (`lock_platforms.located`).

Both are read as TOML (`decoded`), so a tool pinned as an array of
versions — `rust = [{ version = "1.97.1" }, "nightly-…"]`, a second
toolchain for audit:fuzz (#445) — is one tool, and a lock entry is
the same tool however its key is quoted.

Exit 0 with one summary line on stdout when every pinned tool has a
lock entry, or on a skip. Exit 1 with a finding when one has none, or
when the config pins no tool at all: a check that checked nothing does
not pass. Exit 2 when the config or the lock is not TOML, or its
`tools` is not a table: a refusal naming the file, and when both are,
the two refusals together, each named (#2706).
"""

import argparse
from typing import TYPE_CHECKING

from belt import findings
from belt.decoded import UndecodableError, as_object, load_toml
from belt.lock_platforms import located

if TYPE_CHECKING:
    import pathlib

NAME = "lint:toolbelt-lock"
EXIT_ERROR = 2


def tools_of(path: pathlib.Path) -> list[str]:
    """Read the tool names a mise config or lock declares, in order.

    Returns:
        The keys of the document's `tools` table.

    Raises:
        findings.RefusedError: the file is not TOML, or its `tools` is not
            a table, the loader's words beside its name; status EXIT_ERROR.

    """
    try:
        doc = load_toml(path.read_bytes())
        return list(as_object(doc.get("tools", {}), "tools"))
    except UndecodableError as err:
        raise findings.RefusedError(
            f"cannot read {path} — {err}",
            ["a file this cannot read is not one it may pass"],
            status=EXIT_ERROR,
        ) from err


def main(argv: list[str]) -> int:
    """Run the check; see the module docstring for the exit contract.

    Returns:
        The exit status.

    Raises:
        ExceptionGroup: the config, the lock, or both, cannot be read:
            each one's refusal, in that order.
        findings.RefusedError: the config pins no tool.

    """
    argparse.ArgumentParser(
        prog="belt toolbelt-lock",
        description="Every pinned tool has a locked entry (mise config vs mise.lock)",
    ).parse_args(argv)
    found = located()
    if found is None:
        return 0
    config, lock = found
    tools: dict[pathlib.Path, list[str]] = {}
    unread: list[findings.RefusedError] = []
    for path in (config, lock):
        try:
            tools[path] = tools_of(path)
        except findings.RefusedError as refused:
            unread.append(refused)
    if unread:
        raise ExceptionGroup("the config or the lock cannot be read", unread)
    pinned = tools[config]
    locked = set(tools[lock])
    if not pinned:
        raise findings.RefusedError(f"no tools parsed from {config}")
    missing = "".join(f" {tool}" for tool in pinned if tool not in locked)
    if missing:
        findings.finding("", f"{config} pins tools absent from {lock}:{missing}")
        return 1
    print(f"{NAME}: {len(pinned)} tools locked in {lock}")
    return 0
