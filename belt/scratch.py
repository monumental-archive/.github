"""A file a task keeps in the tree, for a tool that has to read it there (#3858).

    config = scratch.kept("tool.json", text)

gives a task the path of a file in FOLDER, at the top of the working
directory, a belt task's tree's top, for a tool that has to be handed a file
from inside the tree, as biome has its config (belt/biome.py). A file no
tool needs there goes in a `tempfile.TemporaryDirectory`, outside the tree.

The file has one fixed place and stays. A program that walks the tree lists
a folder and then opens what it listed, so an entry the belt makes and takes
away ends that program's run: biome's scanner failed so on a folder of
another task's. Nothing here is removed, and nothing is made beside the
file, not even for a moment. Tasks that start together on one tree ask for
the same bytes, so the first writes them and the others leave the file
alone, under a tool that may be reading it.

git ignores the folder by a line in the clone's own exclude file, there
before the folder is. So it is at no moment a file of the repository's to
git, to mise, which caches a lint by the files git does not ignore (#3462),
or to a lint that runs beside the task (#3584).

For a task that is not cached: a cached one's sandbox refuses a write
under the git directory.

Imported, never run; stdlib only.
"""

import os
from pathlib import Path

from belt import decoded, locked, tracked

FOLDER = ".belt"
# The folder as git's exclude file names it.
RULE = f"{FOLDER}/".encode()


def ignore(exclude: Path) -> None:
    """See that the `exclude` file holds RULE, a line of its own."""
    with exclude.open("a+b") as rules:
        rules.seek(0)
        held = rules.read()
        if RULE in decoded.lines(held):
            return
        ended = not held or held.endswith(b"\n")
        rules.write((b"" if ended else b"\n") + RULE + b"\n")


def kept(name: str, text: bytes) -> Path:
    """Keep `text` in the tree's file of this `name`, written where it differs.

    A linked worktree shares the exclude file with its main checkout, and
    has a folder of its own. Tasks that start together take turns, by a lock
    beside the exclude file. A git that cannot name that file is
    `tracked.answer`'s refusal, and nothing is made.

    Returns:
        The file's path, from the root of the file system.

    """
    named = tracked.answer(
        "name its exclude file", ["rev-parse", "--git-path", "info/exclude"]
    )
    exclude = Path(os.fsdecode(named).removesuffix("\n"))
    exclude.parent.mkdir(exist_ok=True)
    path = Path.cwd() / FOLDER / name
    with locked.exclusive(Path(f"{exclude}.lock")):
        ignore(exclude)
        path.parent.mkdir(exist_ok=True)
        if not path.exists() or path.read_bytes() != text:
            path.write_bytes(text)
    return path
