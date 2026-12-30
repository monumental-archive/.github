"""A repository with a history and its last commit checked out (#3659).

`histories.History` makes commits with no work tree, and `trees.standing` a
work tree with no commit. A command that reads its own files and asks git of a
tag or of the last commit's date needs both:

    with checkouts.standing({"speed.toml": text}, tags=["v1.0.0"]):
        found = speed.adoption()

The files are in every commit and in the index. One whose content is None is
gone from the working tree, and `untracked` is on disk alone, as in a tree of
`trees`. Each tag is on a commit of its own after the first, in the order
given, so the last one is HEAD's. With `when` None the branch has no commit.
"""

import contextlib
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from tests.support import histories, trees

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence


@contextlib.contextmanager
def standing(
    files: Mapping[str, str | bytes | None],
    *,
    untracked: Mapping[str, str | bytes] | None = None,
    tags: Sequence[str] = (),
    when: int | None = 1,
) -> Generator[Path]:
    """Stand in the repository, until the block ends.

    `when` is the time of every commit, in seconds since the epoch.

    Yields:
        Its root.

    """
    held = {
        name: os.fsdecode(content.encode() if isinstance(content, str) else content)
        for name, content in files.items()
        if content is not None
    }
    tree = {name: held.get(name, "") for name in files}
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        history = histories.History(root)
        first = histories.Commit(files=tree, when=when or 1)
        made = history.commit(
            first, *(first._replace(parents=(n,)) for n in range(len(tags)))
        )
        history.refs({
            f"refs/tags/{tag}": commit
            for tag, commit in zip(tags, made[1:], strict=True)
        })
        if when is not None:
            history.refs({"refs/heads/main": made[-1]})
        history.track(made[-1])
        trees.write(root, {name: files[name] for name in held})
        trees.write(root, untracked or {})
        with histories.standing(root, {}):
            yield root
