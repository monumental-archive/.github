"""A folder in the tree for the files a task writes for one run (#3584).

    with scratch.folder() as run:
        ...

gives a task a folder of its own under the working directory, a belt
task's tree's top, for a tool that has to be handed a file from inside the
tree, as biome has its config (belt/biome.py). A file no tool needs there
goes in a `tempfile.TemporaryDirectory`, outside the tree.

git ignores the folder and all it holds, by a `.gitignore` of its own, the
form pytest, ruff, mypy and a Python venv give theirs. So nothing a task
writes there is a file of the repository's to git, to mise, which caches a
lint by the files git does not ignore (#3462), or to a lint that runs
beside it.

What the caller writes is in a second folder inside that one, so the
`.gitignore` is there before the first of it and until after the last.

Imported, never run; stdlib only.
"""

import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator


@contextmanager
def folder() -> Generator[Path]:
    """Make the folder for the block, and remove it whatever the block's end.

    Yields:
        Its path, from the root of the file system.

    """
    with tempfile.TemporaryDirectory(prefix=".belt-", dir=Path.cwd()) as ignored:
        Path(ignored, ".gitignore").write_text("*\n")
        with tempfile.TemporaryDirectory(dir=ignored) as run:
            yield Path(run)
