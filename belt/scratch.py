"""A folder in the tree for the files a task writes for one run (#3584).

    with scratch.folder() as run:
        ...

gives a task a folder of its own under the working directory, a belt
task's tree's top, for a tool that has to be handed a file from inside the
tree, as biome has its config (belt/biome.py). A file no tool needs there
goes in a `tempfile.TemporaryDirectory`, outside the tree.

git ignores the folder by a line in the clone's own exclude file, there
before the first folder is made and never taken out. So nothing a task
writes there is at any moment a file of the repository's to git, to mise,
which caches a lint by the files git does not ignore (#3462), or to a lint
that runs beside it. A `.gitignore` in the folder would come and go with
it: mise and git both see it while it is still empty.

For a task that is not cached: a cached one's sandbox refuses a write
under the git directory.

Imported, never run; stdlib only.
"""

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, locked, tracked

if TYPE_CHECKING:
    from collections.abc import Generator

PREFIX = ".belt-"
# The folders, wherever in the tree, as git's exclude file names them.
RULE = f"{PREFIX}*/".encode()


def ignore() -> None:
    """See that the clone's exclude file holds RULE, a line of its own.

    A linked worktree shares the file with its main checkout. Two tasks
    that start together take turns, so the line is written once.
    """
    named = tracked.answer(
        "name its exclude file", ["rev-parse", "--git-path", "info/exclude"]
    )
    exclude = Path(os.fsdecode(named).removesuffix("\n"))
    exclude.parent.mkdir(exist_ok=True)
    with locked.exclusive(Path(f"{exclude}.lock")), exclude.open("a+b") as rules:
        rules.seek(0)
        held = rules.read()
        if RULE in decoded.lines(held):
            return
        ended = not held or held.endswith(b"\n")
        rules.write((b"" if ended else b"\n") + RULE + b"\n")


@contextmanager
def folder() -> Generator[Path]:
    """Make the folder for the block, and remove it whatever the block's end.

    A git that cannot name the exclude file is `tracked.answer`'s refusal,
    and no folder is made.

    Yields:
        Its path, from the root of the file system.

    """
    ignore()
    with tempfile.TemporaryDirectory(prefix=PREFIX, dir=Path.cwd()) as run:
        yield Path(run)
