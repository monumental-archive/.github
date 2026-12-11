"""The canon's `.miserc.toml` and the scaffold's stub are mise ceilings (#2439).

Each row nests a tree inside a scratch directory whose `mise.toml`
defines a task the tree does not, copies the file to the tree's top,
and asks the real mise which tasks it sees, as
tests/unit/test_miserc.py's rows do: every repository copies the stub,
and the canon is a repository.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support.miserc import MISERC, listed, nested

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

CANON = repo_support.CANON


@pytest.mark.parametrize(
    "miserc", [CANON / MISERC, CANON / "scaffold" / MISERC], ids=["canon", "scaffold"]
)
def test_a_nested_tree_loads_nothing_above_it(
    miserc: Path, tmp_path: Path, env: support.Env
) -> None:
    """With the file, the tree lists its own task and not the parent's."""
    tree = nested(tmp_path, miserc)
    assert listed(tree, tmp_path, env) == {"own"}
