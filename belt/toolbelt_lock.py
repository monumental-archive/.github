"""Report tools a mise config pins that its lock does not hold.

Renovate can bump a version line but cannot always refresh the lock:
`mise lock` is an unsafe execution, and `allowedUnsafeExecutions` is a
self-hosted-only setting the hosted App does not offer. A pin that moves
while its checksums stay behind is what this catches, and it fails the
pull request rather than installing something unverified. The gate's
`MISE_LOCKED=1` catches it only for a tool the gate installs; a tool
only an audit or a release leg installs would fail there, after the
merge.

An `npm:` tool installs a tree of packages, which its version does not
pin. A lock of format 5 can (#3280): each of the tool's entries carries
`aube`, the path of the tree `mise lock` wrote beside the lock and its
digest, and that directory holds `aube-lock.yaml`, with a hash for
every package, and `package.json`. So an entry of an `npm:` tool with no
`aube` path is a finding, and so is a tree with either file untracked,
which no other clone can install. The entry's `backend` says which tool
is npm's, since a pin may be the registry's short name: `prettier` is
locked as `npm:prettier`. A tool of another backend is asked for its
entry alone: nothing in the lock can hold more of it.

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
lock entry and every `npm:` one its tree, or on a skip. Exit 1 with a
finding for each of the three that fails, all said in one run, or when
the config pins no tool at all: a check that checked nothing does not
pass. Exit 2 when the config or the lock cannot be read, is not TOML,
its `tools` is not a table or an entry of the lock is not one: a
refusal naming the file, and when both are, the two refusals together,
each named (#2706).
"""

import argparse
import pathlib
from typing import TYPE_CHECKING

from belt import findings
from belt.decoded import as_array, as_object, is_object, toml_file
from belt.lock_platforms import located, readable
from belt.selections import LOCK_TREES
from belt.tracked import has

if TYPE_CHECKING:
    from collections.abc import Callable

NAME = "lint:toolbelt-lock"
# What `mise lock` writes in each tree, both under the lock's digest.
TREE = ("aube-lock.yaml", "package.json")

type Entry = dict[str, object]


def tools_of(path: pathlib.Path) -> list[str]:
    """Read the tool names a mise config pins, in order.

    Returns:
        The keys of the document's `tools` table. A document that is not
        TOML, or whose `tools` is not a table, is refused by `decoded`.

    """
    doc = toml_file(path)
    return list(as_object(doc.get("tools", {}), "tools"))


def entries_of(path: pathlib.Path) -> dict[str, list[Entry]]:
    """Read each tool's entries from a mise lock.

    Returns:
        tool -> its `[[tools.<tool>]]` tables, one for each version. A
        document of another shape is refused by `decoded`.

    """
    doc = toml_file(path)
    return {
        tool: [
            as_object(entry, f"tools.{tool}[{n}]")
            for n, entry in enumerate(as_array(listed, f"tools.{tool}"))
        ]
        for tool, listed in as_object(doc.get("tools", {}), "tools").items()
    }


def attempted[T](
    path: pathlib.Path,
    read: Callable[[pathlib.Path], T],
    unread: list[findings.RefusedError],
) -> T | None:
    """Read one of the two files, keeping its refusal for the group.

    Returns:
        What `read` reads of it; None with the refusal added to `unread`.

    """
    try:
        return readable(path, read)
    except findings.RefusedError as refused:
        unread.append(refused)
        return None


def both(
    config: pathlib.Path, lock: pathlib.Path
) -> tuple[list[str], dict[str, list[Entry]]]:
    """Read what the config pins and what the lock holds.

    Returns:
        The pinned tools, in order, and each locked tool's entries.

    Raises:
        ExceptionGroup: the config, the lock, or both, cannot be read:
            each one's refusal, in that order.

    """
    unread: list[findings.RefusedError] = []
    pinned = attempted(config, tools_of, unread)
    locked = attempted(lock, entries_of, unread)
    if pinned is None or locked is None:
        raise ExceptionGroup("the config or the lock cannot be read", unread)
    return pinned, locked


def is_npm(tool: str, entry: Entry) -> bool:
    """Say whether a lock entry is an npm package's.

    Returns:
        True when its backend, or the tool where it names none, is `npm:`.

    """
    return str(entry.get("backend", tool)).startswith("npm:")


def tree_of(entry: Entry) -> str | None:
    """Read where a lock entry's dependency tree is.

    Returns:
        The path, from the lock's directory; None for an entry with none.

    """
    aube = entry.get("aube")
    path = aube.get("path") if is_object(aube) else None
    return path if isinstance(path, str) else None


def held(lock: pathlib.Path, trees: dict[str, list[str | None]]) -> bool:
    """Hold each npm tool's entries to a tree git tracks.

    `trees` is each tool's, one for each of its npm entries.

    Returns:
        True when every entry names its tree and git tracks both files
        of each; each of the two that fails is a finding.

    """
    unhashed = [tool for tool, paths in trees.items() if None in paths]
    if unhashed:
        findings.finding(
            "",
            f"{lock} holds no dependency tree for: {' '.join(unhashed)}",
            [
                "an npm: tool's version pins none of the packages it installs. Run",
                (
                    f"`mise lock --upgrade`, then commit {lock} and"
                    f" {lock.parent / LOCK_TREES}/"
                ),
            ],
        )
    files = [
        str(lock.parent / tree / name)
        for paths in trees.values()
        for tree in paths
        if tree is not None
        for name in TREE
    ]
    here = pathlib.Path.cwd()
    untracked = [path for path in files if not has(path, root=here)]
    if untracked:
        findings.finding(
            "",
            f"{lock} names dependency trees git does not track; commit:",
            untracked,
        )
    return not unhashed and not untracked


def main(argv: list[str]) -> int:
    """Run the check; see the module docstring for the exit contract.

    Returns:
        The exit status.

    Raises:
        findings.RefusedError: the config pins no tool. A config or lock
            that cannot be read is `both`'s.

    """
    argparse.ArgumentParser(
        prog="belt toolbelt-lock",
        description="Every pinned tool is locked, an npm: one with its dependencies",
    ).parse_args(argv)
    found = located()
    if found is None:
        return 0
    config, lock = found
    pinned, locked = both(config, lock)
    if not pinned:
        raise findings.RefusedError(f"no tools parsed from {config}")
    missing = "".join(f" {tool}" for tool in pinned if tool not in locked)
    if missing:
        findings.finding("", f"{config} pins tools absent from {lock}:{missing}")
    trees = {
        tool: [tree_of(entry) for entry in locked.get(tool, []) if is_npm(tool, entry)]
        for tool in pinned
    }
    if not held(lock, trees) or missing:
        return 1
    print(f"{NAME}: {len(pinned)} tools locked in {lock}")
    return 0
