"""The `.miserc.toml` the canon masters is a mise ceiling (#2439).

Each row nests a tree inside a scratch directory whose `mise.toml`
defines a task the tree does not, copies the file to the tree's top,
and asks the real mise which tasks it sees, as
tests/unit/test_miserc.py's rows do. The file is the master in scaffold/:
lint:canon-files holds every repository's to it, and the canon's own (#3598).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support.miserc import MISERC, listed, nested

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


@pytest.mark.parametrize(
    "parent",
    ["parent", "o'brien", r"D:\a\iiif-server"],
    ids=["plain", "an apostrophe", "a Windows path"],
)
def test_a_nested_tree_loads_nothing_above_it(
    parent: str, tmp_path: Path, env: support.Env
) -> None:
    """With the file, the tree lists its own task and not the parent's.

    mise writes the parent's path into the file and then parses it, so
    the name's quote or backslash is the file's (#3303).
    """
    tree = nested(tmp_path, repo_support.CANON / "scaffold" / MISERC, parent)
    assert listed(tree, tmp_path, env) == {"own"}
