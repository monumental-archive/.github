"""Run a test suite with git pointed at a decoy repository (#1463).

git exports `GIT_DIR` to the hooks it runs in a linked worktree, and
`GIT_INDEX_FILE` to pre-commit, and obeys them whatever the working
directory (#857). A test that runs `git` without scrubbing its
environment therefore writes into the real repository when the suite
runs under a hook, while a direct run and CI stay green.

So the hazard is planted on every run instead of waited for:

- `plant DIR` makes a repository in DIR: one empty commit, a clean
  index, no config from the machine.
- `run DIR -- CMD...` runs CMD with every inherited `GIT_*` removed and
  `GIT_DIR` and `GIT_INDEX_FILE` set at the decoy, which is the hook's
  own topology. `GIT_WORK_TREE` is left unset on purpose: with it set,
  a leaked `git add` from an unrelated directory fails on its pathspec
  instead of staging, and the leak would look like an ordinary error.
  Afterwards the decoy is compared with its state before: HEAD, the
  refs, the index, the config and the working tree. Any difference is
  red, with what changed, and exits 1; otherwise CMD's own status is
  the answer, as belt/tool_run.py's `run` reads it: a signal is 128 and
  its number, and a CMD that cannot be started is refused by name. A
  decoy git can no longer read is refused in git's own words, and exits
  1.

Every git call this helper makes passes its own scrubbed environment:
it runs under the very hook it protects against.
"""

import argparse
import os
import pathlib
import subprocess
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, tool_run, tracked

if TYPE_CHECKING:
    from collections.abc import Iterator

# A git with no user or system config and an identity of its own, so
# the decoy's one commit needs nothing from the machine.
_IDENTITY = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "decoy",
    "GIT_AUTHOR_EMAIL": "decoy@example.invalid",
    "GIT_COMMITTER_NAME": "decoy",
    "GIT_COMMITTER_EMAIL": "decoy@example.invalid",
}

MESSAGE = "a test ran git in the caller's git environment"


def scrubbed() -> dict[str, str]:
    """Return the caller's environment with every `GIT_*` removed.

    Returns:
        A copy of os.environ that names no repository.

    """
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(decoy: pathlib.Path, *args: str) -> str:
    """Run git on the decoy itself, never on what the caller points at.

    The directory and the work tree are named, so a leaked `core.bare`
    or `core.worktree` does not decide what git reads. A git that cannot
    be started is `tool_run.unstarted`'s refusal.

    Returns:
        git's standard output, a byte that is no text kept as
        `os.fsdecode` keeps it.

    Raises:
        tracked.GitUnanswerableError: git exited with any status but 0,
            carrying its words.

    """
    try:
        done = subprocess.run(
            ["git", "-C", str(decoy), "--git-dir=.git", "--work-tree=.", *args],
            env={**scrubbed(), **_IDENTITY},
            capture_output=True,
        )
    except OSError as err:
        tool_run.unstarted(err, "git")
    if done.returncode != 0:
        words = decoded.shown_text(done.stderr).strip()
        msg = f"git {args[0]} failed on the decoy (exit {done.returncode}): {words}"
        raise tracked.GitUnanswerableError(msg)
    return os.fsdecode(done.stdout)


def lines(decoy: pathlib.Path, *args: str) -> list[str]:
    """Run a git command that answers in lines, each ended by a newline.

    Returns:
        The lines, without their ends.

    """
    return git(decoy, *args).split("\n")[:-1]


def plant(decoy: pathlib.Path) -> None:
    """Make the decoy: one empty commit and a clean index."""
    git(decoy, "init")
    git(
        decoy,
        "commit",
        "--allow-empty",
        "-m",
        "decoy",  # pragma: no mutate -- the decoy commit's subject; nothing reads it
    )


def contents(path: pathlib.Path) -> bytes | None:
    """Read one file whole, or say it is absent.

    Returns:
        The file's bytes; None when there is no file.

    """
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


class State(NamedTuple):
    """What a leak could change in the decoy."""

    head: str  # what HEAD names, symbolic or not
    commit: str  # the commit HEAD resolves to; "" on a branch with none
    refs: frozenset[str]  # every ref, as `<oid> <name>`
    index_file: bytes | None  # the index file (`index` is tuple's method)
    config: bytes | None  # the config file
    status: tuple[str, ...]  # `git status --porcelain`, no line when clean


def state(decoy: pathlib.Path) -> State:
    """Read the decoy's state.

    git is asked before a file is read, so a decoy that is no repository
    any more is git's refusal.

    Returns:
        The state, read through a scrubbed git.

    """
    commit = git(decoy, "rev-list", "--ignore-missing", "--max-count=1", "HEAD")
    gitdir = decoy / ".git"
    return State(
        head=os.fsdecode((gitdir / "HEAD").read_bytes()).removesuffix("\n"),
        commit=commit.strip(),
        refs=frozenset(
            lines(decoy, "for-each-ref", "--format=%(objectname) %(refname)")
        ),
        index_file=contents(gitdir / "index"),
        config=contents(gitdir / "config"),
        status=tuple(lines(decoy, "status", "--porcelain", "--untracked-files=all")),
    )


def changes(decoy: pathlib.Path, before: State, after: State) -> Iterator[str]:
    """Say what changed in the decoy, in terms that name the fixture.

    Yields:
        One line per change; none when nothing changed.

    """
    if after.head != before.head:
        yield f"HEAD moved: {before.head} -> {after.head}"
    if after.commit not in {"", before.commit}:
        since = f"{before.commit}..{after.commit}"
        subjects = lines(decoy, "log", "--format=%s", since)
        yield from (f"new commit: {s}" for s in subjects)
    new, lost = after.refs - before.refs, before.refs - after.refs
    for what, refs in (("new or moved", new), ("lost", lost)):
        for ref in sorted(refs):
            _, name = ref.split(" ")
            yield f"{what} ref: {name}"
    if after.config != before.config:
        yield "config rewritten"
    if after.index_file != before.index_file or after.status:
        staged = lines(decoy, "diff", "--cached", "--name-status")
        yield from (f"staged: {line}" for line in staged)
        yield from (f"status: {line}" for line in after.status)
        if not staged and not after.status:
            yield "index rewritten"


def run(decoy: pathlib.Path, command: list[str]) -> int:
    """Run `command` with git aimed at the decoy, then compare.

    Returns:
        1 when the decoy changed, else the command's own status.

    """
    before = state(decoy)
    env = {
        **scrubbed(),
        "GIT_DIR": str(decoy / ".git"),
        "GIT_INDEX_FILE": str(decoy / ".git" / "index"),
    }
    status = tool_run.run(command, env)
    found = list(changes(decoy, before, state(decoy)))
    if found:
        findings.finding(
            "",
            f"{MESSAGE}, running: {' '.join(command)}",
            [*found, "every git call in a test passes a scrubbed env= (#857)"],
        )
        return 1
    return status


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    verb: str
    decoy: pathlib.Path
    command: list[str]


def main(argv: list[str]) -> int:
    """Parse arguments and dispatch.

    Returns:
        0 after planting, or the command's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt git-decoy", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("plant", help="make the decoy repository in DIR")
    p.add_argument("decoy", type=pathlib.Path)
    r = sub.add_parser("run", help="run CMD with git aimed at the decoy")
    r.add_argument("decoy", type=pathlib.Path)
    r.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    decoy = args.decoy.resolve()
    if args.verb == "plant":
        plant(decoy)
        return 0
    if not args.command:
        parser.error("run: no command after the decoy")
    return run(decoy, args.command)
