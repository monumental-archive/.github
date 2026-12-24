"""The one producer of the tracked-file list, for Python (#1986).

mise/tracked.sh's `org_tracked` is the same producer for the shell; the
two run the same git command, so a task body and a helper cannot name
different files.

- `tracked(*pathspecs, root=None)`: the tracked files the pathspecs
  match, git's default pathspec meaning, in git's order. No pathspec is
  the whole index. Read NUL-separated and unquoted, so a name with a
  space, a newline or a non-ASCII letter is one entry, spelled as on
  disk (`os.fsdecode`). With `root`, the listing is that tree's, and no
  `GIT_*` variable reaches git: git exports GIT_DIR to hooks in a
  linked worktree, and `-C` does not outrank it (#857). Raises
  `GitUnanswerableError` on any git status but 0.
- `untracked(*pathspecs, root=None)`: the files on disk that git does
  not track (`git ls-files -o`, ignored files included), read and
  raised as `tracked` is, which shares its one runner: a tool's output
  in a tree, such as a fuzz engine's failing input (#2706).
- `has(path, root=None)`: whether git tracks `path` (#2013), on disk
  or not: an untracked file is absent, a tracked file deleted from the
  working tree present. Raises `GitUnanswerableError` on any git status
  but 0 and 1, so a failed git is never read as absent.
- `unborn(root=None)`: whether the current branch has no commit yet
  (#2803), read from git's statuses, never its words. Raises
  `GitUnanswerableError` as `has` does: a branch git cannot follow, or
  a directory that is no repository, is not one with no commit.
- `ref(name, root=None)`: whether the full ref name exists (#2803), a
  path or a commit of that name being no ref. Raises
  `GitUnanswerableError` as `has` does. `ORIGIN_MAIN` is the default
  branch's, which the commit lints ask for.
- `commit(revision, root=None)`: the id of the commit a revision names,
  None where it names none (#2803): an absent sha, a root commit's
  parent, a blob. Raises `GitUnanswerableError` as `has` does.
- `asked(what, question, root=None, *, no=1)`: git's standard output
  for its yes to any other question, None for its no, which it gives
  with the status `no` (#3063): `has`, `unborn`, `ref` and `commit` are
  built on it. Raises `GitUnanswerableError` on any status but 0 and
  `no`, saying git could not say whether `what`.
- `answer(what, command, root=None)`: git's standard output for any
  other command, as bytes, the environment as `tracked`'s. Raises
  `GitUnanswerableError` on any git status but 0, saying git could not
  do `what`.
- `stdin_paths()`: the list a task body piped in from `org_tracked`,
  NUL-separated on standard input (`typed_std.stdin_bytes`), decoded
  the same way.

Every question the belt asks of the repository it runs in is asked here,
and what a git that failed means is decided here, once (#3063). Another
module starts git only to ask a remote, or on a scratch repository it
made.

Every one but `stdin_paths` raises the one error, its message carrying
git's status and git's own words, and no caller catches it:
belt/launcher.py ends the task with it as one finding (#2453).

A linter reads exactly these files and never walks the tree itself, so
an untracked file (a tool's output, a scratch note) never reaches a
verdict.

stdlib only.
"""

import os
import subprocess
from typing import TYPE_CHECKING

from belt import typed_std

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def split(listing: bytes) -> list[str]:
    """Read a NUL-separated listing.

    Returns:
        Each entry, decoded as a file name, in order.

    """
    return [os.fsdecode(entry) for entry in listing.split(b"\0") if entry]


# The default branch as the last fetch left it, by its full name.
ORIGIN_MAIN = "refs/remotes/origin/main"


class GitUnanswerableError(RuntimeError):
    """Git could not answer: a listing, or a yes or no, it owed a caller."""


def _said(what: str, done: subprocess.CompletedProcess[bytes]) -> str:
    """Say what git could not do, its status and its own words.

    Returns:
        The one error's message.

    """
    words = os.fsdecode(done.stderr).strip()
    return f"git could not {what} (exit {done.returncode}): {words}"


def answer(what: str, command: Sequence[str], root: Path | None = None) -> bytes:
    """Run a git command that answers with its standard output.

    Returns:
        Its standard output.

    Raises:
        GitUnanswerableError: git exited with any status but 0, so it
            could not do `what`.

    """
    done = _run(command, root)
    if done.returncode != 0:
        raise GitUnanswerableError(_said(what, done))
    return done.stdout


def asked(
    what: str, question: Sequence[str], root: Path | None = None, *, no: int = 1
) -> bytes | None:
    """Ask git a question it answers "no" to with status `no`.

    Returns:
        What git printed with its yes, status 0; None for a no.

    Raises:
        GitUnanswerableError: git exited with any other status, so it
            did not say `what`.

    """
    done = _run(question, root)
    if done.returncode not in {0, no}:
        raise GitUnanswerableError(_said(f"say whether {what}", done))
    return done.stdout if done.returncode == 0 else None


def _run(
    command: Sequence[str], root: Path | None
) -> subprocess.CompletedProcess[bytes]:
    """Run git, in `root` where one is given.

    Returns:
        The finished process, whatever its status.

    """
    where, env = _where(root)
    return subprocess.run(["git", *where, *command], capture_output=True, env=env)


def tracked(*pathspecs: str, root: Path | None = None) -> list[str]:
    """List the tracked files the pathspecs match.

    Returns:
        The paths, relative to the tree's top, in git's order.

    """
    return _listed("tracked", [], pathspecs, root)


def untracked(*pathspecs: str, root: Path | None = None) -> list[str]:
    """List the files on disk the pathspecs match that git does not track.

    Returns:
        The paths, relative to the tree's top, in git's order.

    """
    return _listed("untracked", ["-o"], pathspecs, root)


def _listed(
    kind: str, options: list[str], pathspecs: tuple[str, ...], root: Path | None
) -> list[str]:
    """Run `git ls-files -z` with `options` over the pathspecs.

    A git that cannot list them is `answer`'s refusal, naming the `kind`.

    Returns:
        The paths it lists, decoded, in git's order.

    """
    command = ["ls-files", "-z", *options, "--", *pathspecs]
    return split(answer(f"list the {kind} files", command, root))


def _where(root: Path | None) -> tuple[list[str], dict[str, str] | None]:
    """Point git at `root`, with no `GIT_*` variable outranking `-C`.

    Returns:
        The `-C` arguments and the environment, both empty for no root.

    """
    if root is None:
        return [], None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return ["-C", str(root)], env


def has(path: str, root: Path | None = None) -> bool:
    """Say whether git tracks `path`.

    Returns:
        True when git exits 0, False when it exits 1; any other status
        is `asked`'s refusal.

    """
    question = ["ls-files", "--error-unmatch", "--", path]
    return asked(f"{path} is tracked", question, root) is not None


def unborn(root: Path | None = None) -> bool:
    """Say whether the current branch has no commit yet.

    A detached HEAD is on no branch: it names a commit itself. A git
    that cannot say is `asked`'s refusal.

    Returns:
        True when HEAD names a branch and no ref by that name exists.

    """
    head = asked("HEAD is on a branch", ["symbolic-ref", "-q", "HEAD"], root)
    if head is None:
        return False
    branch = os.fsdecode(head).strip()
    return not ref(branch, root)


def ref(name: str, root: Path | None = None) -> bool:
    """Say whether a ref exists, by its full name.

    `--exists` alone tells a ref that is not there, 2, from one git
    cannot read, 1: `--verify` answers 1 to both. A ref naming an object
    git does not hold exists, and the next command to follow it refuses.

    Returns:
        True when git exits 0, False when it exits 2; any other status
        is `asked`'s refusal.

    """
    question = ["show-ref", "--exists", name]
    return asked(f"{name} exists", question, root, no=2) is not None


def commit(revision: str, root: Path | None = None) -> str | None:
    """Name the commit a revision is, where the repository holds one.

    `rev-parse --quiet` alone tells no such commit, 1, from a repository
    git cannot read, 128: `cat-file -e` answers 128 to both.

    Returns:
        Its full id; None when git exits 1. Any other status is
        `asked`'s refusal.

    """
    question = ["rev-parse", "--quiet", "--verify", f"{revision}^{{commit}}"]
    named = asked(f"{revision!r} is a commit", question, root)
    return None if named is None else named.decode().strip()


def stdin_paths() -> list[str]:
    """Read the tracked-file list piped in on standard input.

    A process with none ends in `typed_std.NoStdinError`.

    Returns:
        The paths, in the order given.

    """
    return split(typed_std.stdin_bytes())
