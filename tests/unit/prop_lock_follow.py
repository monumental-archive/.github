"""lock_follow.py's hand-over, on whatever mise does to a tree's locks.

- `main` (V): the locks named and handed over are exactly those that differ
  from what git holds, a removed one listed beside the rest, whichever files
  `mise lock` wrote, and mise is asked with every environment of the tree.
- `main` (V): a tree with no `mise.toml` is a skip, and mise is not asked.
- `main` (V): a mise that fails at any of its four calls is a refusal that
  names the call, and nothing is handed over.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, lock_follow
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

GRAPHS = [".mise/locks/npm-x/1/aube-lock.yaml", ".mise/locks/npm-y/2/package.json"]
LOCKS = ["mise.lock", "mise.go.lock", "mise.rust.lock", *GRAPHS]
KEYS = ["linux-x64", "macos-arm64"]
# Locks that name no platform, one, and both.
TEXT = st.sampled_from([
    "# a\n",
    *(
        '[[tools.x]]\nversion = "1"\n'
        + "".join(f'[tools.x."platforms.{key}"]\n' for key in named)
        for named in (KEYS[:1], KEYS)
    ),
])
CALLS = ["install python aqua:astral-sh/uv", "lock", "config ls", "lock --check"]


class Tree(NamedTuple):
    """One example: a tree's locks, and what mise does to them."""

    root: bool  # whether it has a mise.toml
    environments: set[str]
    held: dict[str, str]
    writes: dict[str, str | None]  # None for a file it removes
    failing: str | None  # the call it fails at

    @property
    def configs(self) -> list[str]:
        """Name the tree's configs."""
        named = [f"mise.{name}.toml" for name in self.environments]
        return ["mise.toml", *named] if self.root else named

    @property
    def moved(self) -> dict[str, str | None]:
        """Name each lock of the tree that ends different, with what it ends as."""
        owned = {config.replace(".toml", ".lock") for config in self.configs}
        return {
            name: text
            for name, text in self.writes.items()
            if name in owned | {*GRAPHS} and text != self.held.get(name)
        }

    def mise(self, call: Call) -> Answer:
        """Stand in for mise, and hold each call to what it is given.

        Returns:
            How the call ended.

        """
        asked = " ".join(call.argv[1:])
        assert call.env["MISE_ENV"] == ",".join(sorted(self.environments))
        unlocked = asked not in CALLS[2:]
        assert call.env.get("MISE_LOCKED") == ("0" if unlocked else None)
        # The lock's runs are one for each platform, or one for them all first.
        written = call.argv[1] == "lock" and unlocked
        if ("lock" if written else asked) == self.failing:
            return Answer(3, err=b"why")
        if written:
            for name, text in self.writes.items():
                Path(name).unlink(missing_ok=True)
                if text is not None:
                    trees.write(Path.cwd(), {name: text})
        return Answer()


TREE = st.builds(
    Tree,
    st.sampled_from([True, True, True, False]),
    st.sets(st.sampled_from(["go", "rust"])),
    st.dictionaries(st.sampled_from(LOCKS), TEXT),
    st.dictionaries(st.sampled_from([*LOCKS, "stray"]), st.none() | TEXT),
    st.sampled_from([None, None, None, *CALLS]),
)


# A graph mise removes, a lock it writes, and a tree of an environment alone.
REMOVED = Tree(
    root=True,
    environments=set(),
    held={GRAPHS[0]: "# a\n"},
    writes={GRAPHS[0]: None},
    failing=None,
)
WRITTEN = REMOVED._replace(writes={"mise.lock": "# a\n"})
ROOTLESS = REMOVED._replace(root=False, environments={"go"})


@given(TREE, st.sampled_from(["set", "empty", "unset"]))
@example(REMOVED, "set")
@example(WRITTEN, "set")
@example(WRITTEN, "unset")
@example(ROOTLESS, "set")
def test_the_locks_that_moved_are_the_ones_handed_over(tree: Tree, handed: str) -> None:
    """Each at its own path; the tree alone is written where none is asked for."""
    with tempfile.TemporaryDirectory() as beside:
        candidates = Path(beside, "out", "candidates")
        env = {"set": {"LOCK_CANDIDATES": str(candidates)}, "unset": {}}
        env["empty"] = {"LOCK_CANDIDATES": ""}
        with (
            trees.standing(dict.fromkeys(tree.configs, "") | tree.held),
            answering(tree.mise, real=["git"], **env[handed]),
        ):
            status, out, err = ended("lock-follow", lambda: lock_follow.main([]))
        given_over = {
            path.relative_to(candidates.parent).as_posix(): path.read_text()
            for path in Path(beside).rglob("*")
            if path.is_file()
        }
    if not tree.root:
        said = "lock-follow: no mise.toml tracked, skipped\n"
        assert (status, out, err, given_over) == (0, said, "", {})
        return
    if tree.failing:
        assert (status, out, given_over) == (1, "", {})
        assert re.search(rf"`mise {tree.failing}( --platform [^`]+)?`", err)
        return
    lines = [
        f"{'removed' if text is None else 'wrote'} {name}"
        for name, text in tree.moved.items()
    ]
    assert (status, err) == (0, "")
    assert sorted(decoded.lines(out)) == sorted(lines or ["every lock is current"])
    want = {f"candidates/{name}": text for name, text in tree.moved.items() if text}
    gone = sorted(name for name, text in tree.moved.items() if text is None)
    if gone:
        want["candidates.deleted"] = "".join(f"{name}\n" for name in gone)
    assert given_over == (want if handed == "set" else {})
