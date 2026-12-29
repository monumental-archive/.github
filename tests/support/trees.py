r"""A git tree a property stands in, planted for one example (#3683).

Hypothesis runs one test many times, so pytest's `tmp_path`, one for a test,
cannot give an example a tree of its own. A property hands `standing` what
it drew:

    with trees.standing(
        {"REUSE.toml": text, "gone.md": None},
        untracked={"note.md": b"\xff"},
        submodules=["vendor/lib"],
    ) as root:
        said = ended("fix:badges", lambda: badges.main(["fix"]))

It is the working directory while the block runs, and holds each state a
file can have for the belt:

- tracked, its content as given;
- tracked and gone from the working tree, for a content of None;
- on disk and not tracked;
- a submodule: an entry of the index that is a commit, and a directory.

The repository is git's own, so `tracked.tracked` and `tracked.has` are
answered by the git that answers them in production, pathspecs and all. It
has no commit, and a property that needs one makes it. Each tree starts from
a copy of one empty repository, so an example costs a `git add` and no `git
init`, and nothing a command does to one tree is in the next.
"""

import atexit
import contextlib
import functools
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Mapping

# The commit each submodule's entry names. git asks for no such commit.
COMMIT = "1" * 40


def git(root: Path, *command: str, given: bytes = b"") -> None:
    """Run git in a tree, `given` its standard input."""
    subprocess.run(
        ["git", "-C", str(root), *command],
        input=given,
        env=support.environment(),
        capture_output=True,
        check=True,
    )


@functools.cache
def empty() -> Path:
    """Make the repository every tree starts as a copy of, once a process.

    Returns:
        Its root, removed when the process ends.

    """
    scratch = tempfile.TemporaryDirectory()
    atexit.register(scratch.cleanup)
    root = Path(scratch.name)
    git(root, "init", "-q", "--template=")
    return root


def write(root: Path, files: Mapping[str, str | bytes | None]) -> None:
    """Write each file under `root`, its bytes as given, None as no bytes."""
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            content.encode() if isinstance(content, str) else content or b""
        )


@contextlib.contextmanager
def standing(
    files: Mapping[str, str | bytes | None],
    *,
    untracked: Mapping[str, str | bytes] | None = None,
    submodules: Collection[str] = (),
) -> Generator[Path]:
    """Stand in a repository of these files, until the block ends.

    A tracked file is added by its name alone, whatever git would read a
    pathspec of the name as, and whatever a `.gitignore` says of it. A name
    is spelled as `tracked.tracked` gives it, a byte that is no UTF-8 as the
    surrogate `os.fsdecode` makes of it.

    Yields:
        Its root.

    """
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        shutil.copytree(empty(), root, dirs_exist_ok=True)
        write(root, files)
        if files:
            names = os.fsencode("\0".join(files))
            by_name = ("--pathspec-from-file=-", "--pathspec-file-nul")
            git(root, "--literal-pathspecs", "add", "-f", *by_name, given=names)
        for name, content in files.items():
            if content is None:
                (root / name).unlink()
        if submodules:
            entries = "".join(f"160000 {COMMIT}\t{name}\0" for name in submodules)
            git(root, "update-index", "-z", "--index-info", given=os.fsencode(entries))
        for name in submodules:
            (root / name).mkdir(parents=True)
        write(root, untracked or {})
        with contextlib.chdir(root):
            yield root
