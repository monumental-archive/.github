"""lock_idempotent.py's verdict, on any locks and whatever mise makes of them.

- `entries` and `moved` (T): two locks written from tables of versions differ
  in exactly the entries that were dropped, added or changed.
- `included_by` (V): an `include` is followed exactly where it stays in the
  repository and is not absolute; else it is refused, by its config.
- `main` (V): a run is green exactly where every lock has its config and is
  what `mise lock` wrote. Each other lock is named: a stray, one that
  drifted, one of a directory mise could not lock, and one, committed or
  fresh, that is no lock. One that is no lock is refused before mise is
  asked for its directory where git holds it, or where mise wrote it for a
  directory whose locks named no platform. The drifted ones that were
  regenerated, and no other, are handed over.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, lock_idempotent
from tests.support import prop_toml, trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

TOOL = st.sampled_from(["rg", "npm:x", "aqua:o/r"])
# A lock's entries, each tool's in order, by version.
VERSIONS = st.dictionaries(
    TOOL, st.lists(st.sampled_from(["1", "2", "3"]), min_size=1, max_size=3)
)


def lock(versions: dict[str, list[str]]) -> dict[str, object]:
    """Build a lock's document.

    Returns:
        The document.

    """
    tools: dict[str, object] = {
        tool: [{"version": version} for version in listed]
        for tool, listed in versions.items()
    }
    return {"tools": tools}


@given(VERSIONS, VERSIONS)
def test_the_entries_that_moved_are_the_ones_that_differ(
    old: dict[str, list[str]], new: dict[str, list[str]]
) -> None:
    """By tool and occurrence."""
    was, now = (
        {f"{t}#{n}": v for t, listed in one.items() for n, v in enumerate(listed, 1)}
        for one in (old, new)
    )
    want = [f"{key} (dropped)" for key in was.keys() - now.keys()]
    want += [f"{key} (added)" for key in now.keys() - was.keys()]
    want += [key for key in was.keys() & now.keys() if was[key] != now[key]]
    found = lock_idempotent.moved(
        lock_idempotent.entries(lock(old), "a"), lock_idempotent.entries(lock(new), "b")
    )
    assert found == sorted(want)


@given(prop_toml.document("tools"))
def test_any_document_has_entries_or_a_refusal_that_names_it(
    doc: dict[str, object],
) -> None:
    """A lock whose tools are no table of lists."""
    tools = doc.get("tools", {})
    if decoded.is_object(tools) and all(map(decoded.is_array, tools.values())):
        assert len(lock_idempotent.entries(doc, "x")) == sum(
            len(listed) for listed in tools.values() if decoded.is_array(listed)
        )
        return
    with pytest.raises(decoded.UndecodableError, match=r"^x: "):
        lock_idempotent.entries(doc, "x")


# An entry that climbs so many directories, and whether it is absolute.
CLIMB = st.tuples(st.integers(0, 3), st.sampled_from([False, False, True]))


@given(st.sampled_from([(), ("a",), ("a", "b")]), st.lists(CLIMB, max_size=2))
def test_an_include_is_followed_only_inside_the_repository(
    above: tuple[str, ...], entries: list[tuple[int, bool]]
) -> None:
    """From the config's own directory; a remote one is mise's to fetch."""
    written = [f"{'/' * absolute}{'../' * up}own.toml" for up, absolute in entries]
    config = "/".join([*above, "mise.toml"])
    text = prop_toml.written({"include": ["git::https://x.org/y.git//z", *written]})
    outside = [absolute or up > len(above) for up, absolute in entries]
    with trees.standing({config: text}):
        if any(outside):
            with pytest.raises(findings.RefusedError) as refused:
                lock_idempotent.included_by(config)
            assert refused.value.subject == config
            assert f"includes {written[outside.index(True)]}," in str(refused.value)
            return
        found = lock_idempotent.included_by(config)
    assert found == [
        "/".join([*above[: len(above) - up], "own.toml"]) for up, _ in entries
    ]


BROKEN = "tools = 1\n"
# A lock that names a platform, which is then what mise is asked for.
PLACED = prop_toml.written({
    "tools": {"rg": [{"version": "2", "platforms": {"linux-x64": {}}}]}
})
TEXT = st.sampled_from([
    prop_toml.written(lock({"rg": ["1"]})),
    PLACED,
    "# another\n",
    BROKEN,
])


class Held(NamedTuple):
    """One lock drawn: what git holds, what mise writes, and its config."""

    old: str
    new: str
    config: bool


def kinds_of(locks: dict[str, Held], *, fails: bool) -> dict[str, str]:
    """Say what a run shows of one directory's locks, where mise fails or not.

    Returns:
        Each lock's kind: `unread` for those of a directory refused for one
        lock that is none, `broken` for one refused by itself.

    """
    owned = [held for held in locks.values() if held.config]
    placed = any(held.old == PLACED for held in owned)
    whole = ""
    if any(held.old == BROKEN for held in owned):
        whole = "unread"
    elif fails:
        whole = "failed"
    elif not placed and any(held.new == BROKEN for held in owned):
        whole = "unread"
    kinds = {}
    for name, held in locks.items():
        if not held.config:
            kinds[name] = "stray"
        elif whole or held.old == held.new:
            kinds[name] = whole or "same"
        else:
            kinds[name] = "broken" if held.new == BROKEN else "drifted"
    return kinds


HELD = st.builds(Held, TEXT, TEXT, st.sampled_from([True, True, False]))
NAMES = st.sampled_from(["mise.lock", "mise.rust.lock"])
# Each directory's locks, and how mise fails on it: not at all, by its status,
# or by not being started.
Drawn = dict[str, tuple[dict[str, Held], str]]
DRAWN: st.SearchStrategy[Drawn] = st.dictionaries(
    st.sampled_from([".", "a", "b/c"]),
    st.tuples(
        st.dictionaries(NAMES, HELD, min_size=1),
        st.sampled_from(["", "", "status", "start"]),
    ),
    max_size=2,
)


def ran(drawn: Drawn, dirty: dict[str, str], candidates: str) -> tuple[int, str, str]:
    """Run the command on a tree of the locks drawn, with a mise that writes theirs.

    The mise writes `dirty` in the tree each time it is asked.

    Returns:
        How the command ended.

    """
    planting: dict[str, str] = {}
    for top, (locks, _) in drawn.items():
        for name, held in locks.items():
            planting[f"{top}/{name}"] = held.old
            if held.config:
                planting[f"{top}/{name.removesuffix('lock')}toml"] = ""

    asked: set[Path] = set()

    def mise(call: Call) -> Answer:
        assert call.cwd is not None
        cwd = Path(call.cwd)
        placed = any(path.read_text() == PLACED for path in cwd.glob("mise*.lock"))
        # A second run is for a platform the first one's locks named.
        where = ["--platform", "linux-x64"] if placed or cwd in asked else []
        assert call.argv[1:] == ["lock", *where]
        asked.add(cwd)
        below = cwd.as_posix().rpartition("/tree")[2].partition("/")[2]
        locks, fails = drawn[below or "."]
        trees.write(Path.cwd(), dirty)
        if fails == "start":
            raise PermissionError(13, "Permission denied")
        if fails:
            return Answer(1, b"no registry\n")
        for path in cwd.glob("mise*.lock"):
            path.write_text(locks[path.name].new)
        return Answer()

    with (
        trees.standing(planting),
        answering(mise, real=["git"], LOCK_CANDIDATES=candidates),
    ):
        return ended("audit:lock-idempotent", lambda: lock_idempotent.main([]))


# What the run says of a lock of each kind, by its path.
SAID = {
    "same": "{} is what `mise lock` writes today\n",
    "stray": "{} has no tracked config beside it —\n",
    "drifted": "{} is NOT what `mise lock` writes today.\n",
}


# A lock that mise writes with a difference outside every entry.
OUTSIDE = Held("# one\n", "# another\n", config=True)
# And one whose entry it moves.
MOVED = Held(
    prop_toml.written(lock({"rg": ["1"]})),
    prop_toml.written(lock({"rg": ["2"]})),
    config=True,
)
# And one that names a platform, which mise writes as no lock.
SPOILED = Held(PLACED, BROKEN, config=True)
# And one that names no platform until mise has written it.
NAMED = Held("# one\n", PLACED, config=True)


@given(
    drawn=DRAWN,
    dirty=st.sampled_from([dict[str, str](), {"stray": "x"}]),
    handed=st.booleans(),
)
@example(drawn={".": ({"mise.lock": OUTSIDE}, "")}, dirty={}, handed=True)
@example(drawn={"a": ({"mise.lock": OUTSIDE}, "start")}, dirty={}, handed=True)
@example(drawn={"a": ({"mise.lock": OUTSIDE}, "status")}, dirty={}, handed=True)
@example(drawn={".": ({"mise.lock": MOVED}, "")}, dirty={}, handed=True)
@example(drawn={".": ({"mise.lock": SPOILED}, "")}, dirty={}, handed=True)
@example(drawn={".": ({"mise.lock": NAMED}, "")}, dirty={}, handed=True)
def test_a_lock_is_green_only_as_mise_writes_it(
    *, drawn: Drawn, dirty: dict[str, str], handed: bool
) -> None:
    """Every verdict is said, the last line but its remedy naming the red ones."""
    with tempfile.TemporaryDirectory() as beside:
        candidates = Path(beside, "candidates")
        status, out, err = ran(drawn, dirty, str(candidates) if handed else "")
        given_over = {
            path.relative_to(candidates).as_posix(): path.read_text()
            for path in candidates.rglob("*")
            if path.is_file()
        }
    kinds = {
        Path(top, name).as_posix(): (locks[name], kind)
        for top, (locks, fails) in drawn.items()
        for name, kind in kinds_of(locks, fails=bool(fails)).items()
    }
    # mise is asked for a directory unless git holds a lock there that is none.
    owned = {
        top: ([held.old for held in locks.values() if held.config], fails)
        for top, (locks, fails) in drawn.items()
    }
    asked = {
        top: fails
        for top, (olds, fails) in owned.items()
        if olds and BROKEN not in olds
    }
    changed = bool(dirty) and bool(asked)
    green = not changed and all(kind == "same" for _, kind in kinds.values())
    assert status == (0 if green else 1)
    assert ("the working tree CHANGED" in err) == changed
    for path, (_, kind) in kinds.items():
        for each, words in SAID.items():
            said = f"lock-idempotent: {words.format(path)}" in out + err
            assert said == (kind == each), (path, each)
    unread = {
        Path(path).parent for path, (_, kind) in kinds.items() if kind == "unread"
    }
    assert err.count("tools is not an object") == len(unread) + sum(
        kind == "broken" for _, kind in kinds.values()
    )
    assert err.count("CANNOT_JUDGE") == sum(f == "status" for f in asked.values())
    assert err.count("mise: Permission denied") == sum(
        fails == "start" for fails in asked.values()
    )
    red = {path for path, (_, kind) in kinds.items() if kind in {"stray", "drifted"}}
    summed = [line for line in decoded.lines(err) if "drifted from today's" in line]
    assert [{*line.split(": ")[-1].split()} for line in summed] == (
        [red] if red else []
    )
    assert given_over == {
        path: held.new
        for path, (held, kind) in kinds.items()
        if handed and kind == "drifted"
    }
