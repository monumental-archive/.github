"""A tree's `.miserc.toml` is its own mise ceiling (#2439).

mise reads `.miserc.toml` before it looks for config, and the line it
carries makes the tree's parent the ceiling: nothing above the tree is
loaded, however mise is started. A worktree nested inside its main
checkout is the case it is for, so each row nests a tree two levels
inside a scratch directory whose `mise.toml` defines a task the tree
does not, and asks the real mise which tasks it sees in the tree.

The row here plants no file: the defect the file fixes. The canon's
own file and the scaffold's stub are tests/repo/test_miserc.py's rows:
every repository holds the stub's text, and the canon is a repository.
Neither the
environment nor a hook supplies a ceiling here: `MISE_CEILING_PATHS`
is not on the suite's allow-list (support.INHERITED), so the row's mise
has none but the file's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.support.miserc import listed, nested

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


def test_without_the_file_the_parent_leaks_in(tmp_path: Path, env: support.Env) -> None:
    """The defect the file fixes: with none, the parent's task is listed."""
    tree = nested(tmp_path, None)
    assert listed(tree, tmp_path, env) == {"own", "stale"}
