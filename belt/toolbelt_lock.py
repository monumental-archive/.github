"""Hold a tree's mise locks to what a locked install takes (#3548).

A lock can hold an entry with nothing behind it: `mise lock` on a tag
with no release writes the version and no download, and exits 0. The
gate's locked installs refuse such an entry only for a tool the gate
installs; one only an audit or a release leg installs would fail there,
after the merge. So mise is asked, before any install: `mise lock
--check` names every pinned tool a locked install would refuse, on every
platform of the lock, and its words are the finding (`check`). It covers
a pin the lock does not hold, which is what Renovate leaves where it
moves a version line and cannot write the lock.

mise reads the disk, and a clone holds what git tracks, so two things
stay the lint's own. Each lock, and both files of the dependency tree of
each `npm:` and `pipx:` tool (a lockfile with a hash for every package, and
the manifest it was resolved from), must be tracked. And the version of
such a tool pins none of the packages it installs, which mise accepts in a
lock older than format 5 (#3280, #3618): an entry of one that names no
tree is a finding. The entry's `backend` says whose the tool is, since a
pin may be the registry's short name: `prettier` is locked as
`npm:prettier`, and `yamllint` as `pypi:yamllint`, mise's own name for
`pipx:`.

Usage:

    belt toolbelt-lock

The configs are the root's and each environment's that git tracks in the
working directory, each with the belt's files it includes (#3459), and
each one's lock is the file beside it (#3460). No config is a skip, said
so, and so are configs that pin no tool in a tree with no lock. `belt
lock-follow` runs the same `check` on the locks it wrote.

Exit 0 with one summary line on stdout for each lock, or on a skip. Exit
1 with a finding for each check that fails, all said in one run, or when
the configs pin no tool beside a lock that git tracks: a check that
checked nothing does not pass. Exit 2 when a config or a lock cannot be
read, is not TOML, its `tools` is not a table or an entry of the lock is
not one: a refusal naming the file, every such file's together (#2706).
"""

import argparse
import os
import pathlib
import subprocess
from typing import TYPE_CHECKING, NamedTuple

from belt import findings, mise_config, own_config, tool_run, workflow_command
from belt.decoded import (
    as_array,
    as_object,
    as_path,
    is_object,
    lines,
    shown_text,
    toml_file,
)
from belt.lock_platforms import readable
from belt.selections import LOCK_TREES
from belt.skipped import skipped
from belt.tracked import has

if TYPE_CHECKING:
    from collections.abc import Callable

NAME = "lint:toolbelt-lock"

# The files of the dependency tree of each entry of one tool, from the lock's
# directory; none for an entry that names no tree.
type Trees = list[list[pathlib.Path]]


class Layout(NamedTuple):
    """How `mise lock` keeps the dependency trees of one backend's tools."""

    key: str  # what an entry names its tree by
    files: tuple[str, str]  # what is in each, both under the lock's digest


UV = Layout("uv", ("uv.lock", "pyproject.toml"))
# Each backend that installs a tree of packages and locks it.
LAYOUTS = {
    "npm:": Layout("aube", ("aube-lock.yaml", "package.json")),
    "pipx:": UV,
    "pypi:": UV,
}


class Pair(NamedTuple):
    """The lock beside one config, and what each holds."""

    lock: pathlib.Path
    pinned: list[str]  # the tools the config pins, in order
    trees: dict[str, Trees]


def environments(configs: list[str]) -> str:
    """Name every environment of the tree, as MISE_ENV takes them.

    `configs` are `mise_config.tree_configs`'s.

    Returns:
        The names, joined by commas; "" for the root's config alone.

    """
    return ",".join(
        mise_config.environment_of(config)
        for config in configs
        if config != mise_config.ROOT_CONFIG
    )


def asked(why: str, named: str, *args: str) -> None:
    """Run mise on the tree, keeping what it says for the finding.

    `named` are the environments of the tree, as MISE_ENV takes them.

    Raises:
        findings.RefusedError: it exited with any status but 0: `why`, and
            its own words. One that cannot be started is
            `tool_run.unstarted`'s.

    """
    # The lock judged is the repository's, so the mise asked reads its config,
    # in the gate too, where the mise that started this reads another (#3550).
    env = own_config.own(os.environ) | {"MISE_COLOR": "0", "MISE_ENV": named}
    command = ["mise", *args]
    try:
        done = subprocess.run(command, env=env, capture_output=True)
    except OSError as err:
        tool_run.unstarted(err, "mise")
    if done.returncode:
        raise findings.RefusedError(
            f"`mise {' '.join(args)}` {why}", lines(shown_text(done.stderr))
        )


def check(configs: list[str]) -> None:
    """Ask mise what a locked install would refuse, on every platform.

    `mise lock --check` reads the locks on disk and writes nothing. It
    fetches nothing either, so where an environment includes a file by
    `git::` and no task has named that environment yet, it cannot load the
    config. So mise loads every one first, which fetches each include at
    the commit it names.

    A config mise cannot load, or a lock it would refuse, is `asked`'s
    refusal.
    """
    named = environments(configs)
    asked("cannot load the tree's configs", named, "config", "ls")
    asked("refuses the locks", named, "lock", "--check")


def layout_of(tool: str, entry: dict[str, object]) -> Layout | None:
    """Say how a lock entry's dependency tree is kept, by its backend.

    Returns:
        The layout of its backend, or of the tool's own name where it names
        none; None for a backend that locks no tree.

    """
    backend = str(entry.get("backend", tool))
    return next(
        (layout for prefix, layout in LAYOUTS.items() if backend.startswith(prefix)),
        None,
    )


def files_of(
    entry: dict[str, object], layout: Layout, where: str
) -> list[pathlib.Path]:
    """Name the files of a lock entry's dependency tree.

    A string no path can hold is `decoded`'s refusal, naming `where`.

    Returns:
        Each path, from the lock's directory; none where the entry names no
        tree.

    """
    graph = entry.get(layout.key)
    path = graph.get("path") if is_object(graph) else None
    if not isinstance(path, str):
        return []
    tree = as_path(path, f"{where}.{layout.key}.path")
    return [tree / name for name in layout.files]


def trees_of(path: pathlib.Path) -> dict[str, Trees]:
    """Read what a mise lock's entries keep of their dependency trees.

    Returns:
        tool -> one for each of its `[[tools.<tool>]]` tables whose backend
        locks a tree. A document of another shape is refused by `decoded`.

    """
    trees: dict[str, Trees] = {}
    for tool, listed in as_object(toml_file(path).get("tools", {}), "tools").items():
        trees[tool] = []
        for n, raw in enumerate(as_array(listed, f"tools.{tool}")):
            where = f"tools.{tool}[{n}]"
            entry = as_object(raw, where)
            if (layout := layout_of(tool, entry)) is not None:
                trees[tool].append(files_of(entry, layout, where))
    return trees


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


def read_pairs(configs: list[str]) -> list[Pair]:
    """Read what each config pins and what the lock beside it holds.

    A lock that is not there holds nothing: mise says so (`check`).

    Returns:
        Each pair, in the configs' order.

    Raises:
        ExceptionGroup: some of the files cannot be read: each one's
            refusal, in that order.

    """
    unread: list[findings.RefusedError] = []
    read: list[Pair] = []
    for name in configs:
        config, lock = pathlib.Path(name), pathlib.Path(mise_config.lock_of(name))
        pinned = attempted(config, mise_config.tools, unread)
        trees = attempted(lock, trees_of, unread) if lock.is_file() else {}
        read.append(Pair(lock, list(pinned or {}), trees or {}))
    if unread:
        raise ExceptionGroup("a config or a lock cannot be read", unread)
    return read


def upgrade(lock: str) -> str:
    """Spell the command that gives a lock its trees.

    Returns:
        It, under the environment whose lock this is.

    """
    named = mise_config.environment_of(lock)
    under = f"MISE_ENV={named} " if named else ""
    return f"{under}mise lock --upgrade"


def judged(pair: Pair) -> bool:
    """Hold each tool that installs a tree to it, and mise's files to git.

    Returns:
        True when every entry that owes a tree names it, and git tracks the
        lock and both files of each tree; each of the two that fails is a
        finding.

    """
    trees = {tool: pair.trees.get(tool, []) for tool in pair.pinned}
    unhashed = [tool for tool, held in trees.items() if not all(held)]
    if unhashed:
        findings.finding(
            "",
            f"{pair.lock} holds no dependency tree for: {' '.join(unhashed)}",
            [
                "a version pins none of the packages such a tool installs. Run",
                (
                    f"`{upgrade(str(pair.lock))}`, then"
                    f" `{mise_config.WRITE_LOCKS}`, and commit each lock they"
                    f" write and {pair.lock.parent / LOCK_TREES}/"
                ),
            ],
        )
    files = [
        pair.lock,
        *(
            pair.lock.parent / file
            for held in trees.values()
            for named in held
            for file in named
        ),
    ]
    here = pathlib.Path.cwd()
    # One that is not on disk is mise's to name.
    untracked = [
        str(file) for file in files if file.is_file() and not has(str(file), root=here)
    ]
    if untracked:
        findings.finding(
            "", "git does not track what mise reads to install; commit:", untracked
        )
    return not unhashed and not untracked


def main(argv: list[str]) -> int:
    """Run the check; see the module docstring for the exit contract.

    Returns:
        The exit status.

    Raises:
        findings.RefusedError: the configs pin no tool beside a lock. A config or lock
            that cannot be read is `read_pairs`'s.

    """
    argparse.ArgumentParser(
        prog="belt toolbelt-lock",
        description="A locked install takes every pinned tool, on every platform",
    ).parse_args(argv)
    configs = mise_config.tree_configs(pathlib.Path.cwd())
    if not configs:
        return skipped("no mise config")
    pairs = read_pairs(configs)
    # A config that pins nothing owes no lock.
    pinning = [pair for pair in pairs if pair.pinned]
    if not pinning:
        here = pathlib.Path.cwd()
        if not any(has(str(pair.lock), root=here) for pair in pairs):
            return skipped("no tool pinned and no mise.lock")
        raise findings.RefusedError(f"no tools parsed from {', '.join(configs)}")
    # mise's red hides none of the lint's own, and no pair's hides another's.
    red = False
    try:
        check(configs)
    except findings.RefusedError as refused:
        refused.write()
        red = True
    for pair in pinning:
        red |= not judged(pair)
    if red:
        return 1
    for pair in pinning:
        workflow_command.say(f"{NAME}: {len(pair.pinned)} tools locked in {pair.lock}")
    return 0
