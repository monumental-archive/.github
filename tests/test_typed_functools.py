"""The typed `cache` is functools's at run time (#2459).

Each row caches a reader of test_gate_tools.py's `Tree`, as that file's
readers are cached, and counts the reads: the same tree is read once,
and a distinct tree is read again. The type `cache` gives is
lint:python-types' to hold.
"""

from typing import TYPE_CHECKING

from belt.testing.typed_functools import cache
from tests.repo.test_gate_tools import Tree

if TYPE_CHECKING:
    from pathlib import Path


class Reads:
    """A reader of one name in a tree, cached, and every tree it read."""

    def __init__(self) -> None:
        """Read nothing yet."""
        self.trees: list[Tree] = []
        self.read = cache(self.uncached)

    def uncached(self, tree: Tree, name: str) -> str:
        """Read a name in a tree, and record the read.

        Returns:
            Where the name sits in the tree's belt.

        """
        self.trees.append(tree)
        return (tree.belt / name).as_posix()


def test_the_same_tree_is_a_hit(tmp_path: Path) -> None:
    """A tree equal to one read before is answered without a read."""
    reads = Reads()
    one = Tree(tmp_path / "one", tmp_path / "one" / "belt")
    first = reads.read(one, "x.sh")
    again = reads.read(Tree(one.belt, one.package), "x.sh")
    assert (first, again) == ((one.belt / "x.sh").as_posix(),) * 2
    assert reads.trees == [one]


def test_a_distinct_tree_is_a_miss(tmp_path: Path) -> None:
    """A tree not read before is read, and answered for itself."""
    reads = Reads()
    one = Tree(tmp_path / "one", tmp_path / "one" / "belt")
    two = Tree(tmp_path / "two", tmp_path / "two" / "belt")
    answers = [reads.read(one, "x.sh"), reads.read(two, "x.sh")]
    assert answers == [(one.belt / "x.sh").as_posix(), (two.belt / "x.sh").as_posix()]
    assert reads.trees == [one, two]
