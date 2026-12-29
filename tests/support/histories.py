"""A git history a row makes from data, with no work tree (#3701).

`git commit` starts several processes for each commit, and a property makes a
history for every example it draws. `History` hands git the whole of one in a
single `git fast-import`, any byte of a message, an address, a file's name or
its content as the row gives it, and writes no work tree:

    history = histories.History(root)
    base, head = history.commit(
        histories.Commit(files={"a": "1"}),
        histories.Commit(b"fix: x", {"a": "2"}, parents=(0,)),
    )
    history.refs({"refs/remotes/origin/main": base, "HEAD": head})

A name, a text or an address of the origin holds a byte that is no UTF-8 as the
surrogate `os.fsdecode` makes of it.

`standing` steps into the repository with no git settings but its own, and puts
the environment back. It is for code that reads commits. Code that reads files
on disk or the index alone takes `trees.standing` (tests/support/trees.py),
which plants a work tree and makes no commit.
"""

import contextlib
import os
import subprocess
from typing import TYPE_CHECKING, NamedTuple

import pytest

from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from pathlib import Path

NO_FILES: Mapping[str, str] = {}


class Commit(NamedTuple):
    """One commit: its message, its whole tree, its parents, who made it, when.

    A parent is an earlier commit of the same call by its place in it, or any
    commit by its id. `when` is in seconds since the epoch, and `executable`
    names the files whose mode is 100755.
    """

    message: bytes = b"change"
    files: Mapping[str, str] = NO_FILES
    parents: tuple[int | str, ...] = ()
    email: bytes = b"author@example.invalid"
    when: int = 1
    executable: frozenset[str] = frozenset()


class History:
    """A repository with no work tree checked out, made from data."""

    def __init__(self, root: Path, object_format: str = "sha1") -> None:
        """Make an empty repository at `root`, on a branch with no commit.

        `object_format` is git's name for the hash its ids are.
        """
        self.root = root
        self.object_format = object_format
        self.store = root / ".git"
        self.count = 0
        for folder in ("objects", "refs"):
            (self.store / folder).mkdir(parents=True)
        (self.store / "HEAD").write_text("ref: refs/heads/main\n")
        self.origin(".")

    def origin(self, url: str) -> None:
        """Name `origin`: itself as it is made, or wherever `url` is.

        No housekeeping of git's own runs beside a row.
        """
        config = (
            "[core]\n\trepositoryformatversion = 1\n"
            f"[extensions]\n\tobjectformat = {self.object_format}\n"
            f'[remote "origin"]\n\turl = {url}\n'
            "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n"
        )
        (self.store / "config").write_bytes(os.fsencode(config))

    def git(self, *args: str, stdin: bytes | None = None) -> bytes:
        """Run git in the repository, whatever `GIT_*` name the row states.

        Returns:
            Its standard output.

        """
        command = ["git", "-C", str(self.root), *args]
        return subprocess.run(
            command,
            input=stdin,
            env=support.environment(),
            capture_output=True,
            check=True,
        ).stdout

    def commit(self, *commits: Commit) -> list[str]:
        """Write the commits, each after the ones before it.

        Returns:
            Their ids, in order.

        """
        stream = b"feature done\n"
        for mark, made in enumerate(commits, start=1):
            stream += b"commit refs/planted/%d\nmark :%d\n" % (self.count, mark)
            stream += b"committer planted <%s> %d +0000\n" % (made.email, made.when)
            stream += b"data %d\n%s\n" % (len(made.message), made.message)
            for place, parent in enumerate(made.parents):
                word = "merge" if place else "from"
                named = f":{parent + 1}" if isinstance(parent, int) else parent
                stream += f"{word} {named}\n".encode()
            stream += b"deleteall\n"
            for name, text in made.files.items():
                held = os.fsencode(text)
                mode = b"100755" if name in made.executable else b"100644"
                stream += b"M %s inline %s\n" % (mode, quoted(name))
                stream += b"data %d\n%s\n" % (len(held), held)
            self.count += 1
        marks = self.store / "marks"
        self.git(
            "fast-import",
            "--quiet",
            f"--export-marks={marks}",
            stdin=stream + b"done\n",
        )
        ids = dict(line.split() for line in marks.read_text().splitlines())
        return [ids[f":{mark}"] for mark in range(1, len(commits) + 1)]

    def refs(self, names: Mapping[str, str]) -> None:
        """Point each ref, or a detached HEAD, at a commit."""
        for name, commit in names.items():
            path = self.store / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{commit}\n")

    def track(self, commit: str) -> None:
        """Fill the index with a commit's tree, so its files are the tracked ones."""
        self.git("read-tree", commit)


def quoted(name: str) -> bytes:
    """Spell a file's name for git, every byte of it an octal escape.

    Returns:
        The name, quoted as C quotes one.

    """
    return b'"%s"' % b"".join(b"\\%03o" % byte for byte in os.fsencode(name))


@contextlib.contextmanager
def standing(root: Path, environ: Mapping[str, str]) -> Generator[pytest.MonkeyPatch]:
    """Stand in a repository as a command does, `environ` stated.

    Yields:
        The patch, undone when the block ends.

    """
    stated = {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        **environ,
    }
    with pytest.MonkeyPatch.context() as patched:
        for name, value in stated.items():
            patched.setenv(name, value)
        patched.chdir(root)
        yield patched
