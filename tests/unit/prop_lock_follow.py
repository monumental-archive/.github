"""lock_follow.py's hand-over, on whatever mise does to a tree's locks.

- `main` (V): the locks named and handed over are exactly those that differ
  from what git holds, a removed one listed beside the rest, whichever files
  `mise lock` wrote, and mise is asked with every environment of the tree.
- `main` (V): a mise that fails at any of its four calls is a refusal that
  names the call, and nothing is handed over.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import lock_follow
from tests.support import planted, trees
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Mapping


GRAPHS = [".mise/locks/npm-x/1/aube-lock.yaml", ".mise/locks/npm-y/2/package.json"]
LOCKS = ["mise.lock", "mise.go.lock", "mise.rust.lock", *GRAPHS]
TEXT = st.sampled_from(["a\n", "b\n"])
CALLS = ["install python aqua:astral-sh/uv", "lock", "config ls", "lock --check"]


class Tree(NamedTuple):
    """One example: a tree's locks, and what mise does to them."""

    environments: set[str]
    held: dict[str, str]
    writes: dict[str, str | None]  # None for a file it removes
    failing: str | None  # the call it fails at

    @property
    def configs(self) -> list[str]:
        """Name the tree's configs."""
        return ["mise.toml", *(f"mise.{name}.toml" for name in self.environments)]

    @property
    def moved(self) -> dict[str, str | None]:
        """Name each lock of the tree that ends different, with what it ends as."""
        owned = {config.replace(".toml", ".lock") for config in self.configs}
        return {
            name: text
            for name, text in self.writes.items()
            if name in owned | {*GRAPHS} and text != self.held.get(name)
        }

    def mise(
        self, args: list[str], *, env: Mapping[str, str] | None, cwd: Path
    ) -> tuple[int, str, str]:
        """Stand in for mise, and hold each call to what it is given.

        Returns:
            How the call ended.

        """
        call = " ".join(args)
        assert env is not None
        assert env["MISE_ENV"] == ",".join(sorted(self.environments))
        assert env.get("MISE_LOCKED") == ("0" if call in CALLS[:2] else None)
        if call == self.failing:
            return 3, "", "why"
        if call == "lock":
            for name, text in self.writes.items():
                (cwd / name).unlink(missing_ok=True)
                if text is not None:
                    trees.write(cwd, {name: text})
        return 0, "", ""


TREE = st.builds(
    Tree,
    st.sets(st.sampled_from(["go", "rust"])),
    st.dictionaries(st.sampled_from(LOCKS), TEXT),
    st.dictionaries(st.sampled_from([*LOCKS, "stray"]), st.none() | TEXT),
    st.sampled_from([None, None, None, *CALLS]),
)


@given(TREE, st.sampled_from(["set", "empty", "unset"]))
def test_the_locks_that_moved_are_the_ones_handed_over(tree: Tree, handed: str) -> None:
    """Each at its own path; the tree alone is written where none is asked for."""
    with (
        tempfile.TemporaryDirectory() as beside,
        trees.standing(dict.fromkeys(tree.configs, "") | tree.held),
        planted.answering(mise=tree.mise),
        pytest.MonkeyPatch.context() as patched,
    ):
        candidates = Path(beside, "out", "candidates")
        if handed != "unset":
            patched.setenv("LOCK_CANDIDATES", str(candidates) * (handed == "set"))
        status, out, err = ended("lock-follow", lambda: lock_follow.main([]))
        given_over = {
            path.relative_to(candidates.parent).as_posix(): path.read_text()
            for path in Path(beside).rglob("*")
            if path.is_file()
        }
    if tree.failing:
        assert (status, out, given_over) == (1, "", {})
        assert f"`mise {tree.failing}`" in err
        return
    lines = [
        f"{'removed' if text is None else 'wrote'} {name}"
        for name, text in tree.moved.items()
    ]
    assert (status, err) == (0, "")
    assert sorted(out.splitlines()) == sorted(lines or ["every lock is current"])
    want = {f"candidates/{name}": text for name, text in tree.moved.items() if text}
    gone = sorted(name for name, text in tree.moved.items() if text is None)
    if gone:
        want["candidates.deleted"] = "".join(f"{name}\n" for name in gone)
    assert given_over == (want if handed == "set" else {})
