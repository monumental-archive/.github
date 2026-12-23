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
- `stdin_paths()`: the list a task body piped in from `org_tracked`,
  NUL-separated on standard input (`typed_std.stdin_bytes`), decoded
  the same way.

`tracked`, `untracked`, `has` and `unborn` raise the one error, its
message carrying git's status and git's own words, and no caller catches
it: belt/launcher.py ends the task with it as one finding (#2453).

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
    from pathlib import Path


def split(listing: bytes) -> list[str]:
    """Read a NUL-separated listing.

    Returns:
        Each entry, decoded as a file name, in order.

    """
    return [os.fsdecode(entry) for entry in listing.split(b"\0") if entry]


class GitUnanswerableError(RuntimeError):
    """Git could not answer: a listing, or a yes or no, it owed a caller."""


def _said(stderr: bytes) -> str:
    """Read git's own words.

    Returns:
        Its stderr, decoded as a file name is and stripped.

    """
    return os.fsdecode(stderr).strip()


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

    Returns:
        The paths it lists, decoded, in git's order.

    Raises:
        GitUnanswerableError: git exited with any status but 0, naming
            the `kind` of files it could not list.

    """
    where, env = _where(root)
    done = subprocess.run(
        ["git", *where, "ls-files", "-z", *options, "--", *pathspecs],
        capture_output=True,
        env=env,
    )
    if done.returncode != 0:
        raise GitUnanswerableError(
            f"git could not list the {kind} files (exit {done.returncode}):"
            f" {_said(done.stderr)}"
        )
    return split(done.stdout)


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
        is `_asked`'s refusal.

    """
    question = ["ls-files", "--error-unmatch", "--", path]
    return _asked(f"{path} is tracked", question, root) is not None


def unborn(root: Path | None = None) -> bool:
    """Say whether the current branch has no commit yet.

    A detached HEAD is on no branch: it names a commit itself. A git
    that cannot say is `_asked`'s refusal.

    Returns:
        True when HEAD names a branch and no ref by that name exists.

    """
    head = _asked("HEAD is on a branch", ["symbolic-ref", "-q", "HEAD"], root)
    if head is None:
        return False
    branch = os.fsdecode(head).strip()
    question = ["show-ref", "--verify", "--quiet", branch]
    return _asked(f"{branch} has a commit", question, root) is None


def _asked(what: str, question: list[str], root: Path | None) -> bytes | None:
    """Ask git a question it answers "no" to with status 1.

    Returns:
        What git printed with its yes, status 0; None for a no.

    Raises:
        GitUnanswerableError: git exited with any other status, so it
            did not say `what`.

    """
    where, env = _where(root)
    done = subprocess.run(["git", *where, *question], capture_output=True, env=env)
    if done.returncode not in {0, 1}:
        raise GitUnanswerableError(
            f"git could not say whether {what} (exit {done.returncode}):"
            f" {_said(done.stderr)}"
        )
    return done.stdout if done.returncode == 0 else None


def stdin_paths() -> list[str]:
    """Read the tracked-file list piped in on standard input.

    A process with none ends in `typed_std.NoStdinError`.

    Returns:
        The paths, in the order given.

    """
    return split(typed_std.stdin_bytes())
