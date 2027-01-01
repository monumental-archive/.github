"""cargo_workspace.py's reads of cargo, on any answer (#3652, #3974).

The properties of `test_cargo_workspace.py`'s fixed rows, over every status
a process can end with and any bytes it prints:

- R: a cargo that failed is refused with its own status, whatever it
  printed; one that did not is read when it printed one JSON object, and
  refused otherwise. No answer reads as a workspace with no crates.
- T: of a workspace's packages, those taken by what `cargo tree` prints are
  the ones cargo builds, for any packages asked for, kinds of edge and
  target: no other the lock holds, and each in cargo's order.
- L: whatever `cargo tree` prints is read whole, each crate by a line that
  names it, or refused; a cargo that failed is refused with its status.
- J: of the packages of one name and version, all are built, none is, or
  the two answers are refused by that name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from collections import Counter
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import cargo_workspace, decoded, findings
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_cargo_metadata import (
    TREE_EDGES,
    TREE_TARGETS,
    WORKSPACES,
    Workspace,
)
from tests.support.prop_json import JSON

# A status of its own, or the signal that ended it.
STATUS = st.just(0) | st.integers(-15, 255)
EDGES = st.lists(st.sampled_from([*TREE_EDGES]), min_size=1, unique=True).map(",".join)
# No argument holds a NUL.
WHERE = st.lists(
    st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8),
    max_size=3,
)


def answered(
    status: int, printed: bytes, where: list[str]
) -> tuple[dict[str, object] | None, list[str], list[int]]:
    """Read the workspace from a cargo that ends so.

    Returns:
        What was read, the refusals' words, and their statuses.

    """

    def cargo(call: Call) -> Answer:
        assert call.argv[-len(where) - 1 :] == ["--locked", *where]
        return Answer(status, printed)

    with answering(cargo):
        found = outcome(lambda: cargo_workspace.workspace(where))
    if isinstance(found, findings.RefusedError):
        return None, [str(found)], [found.status]
    return found, [], []


@given(STATUS, WORKSPACES.map(Workspace.document) | JSON, WHERE)
@example(0, [], [])
@example(101, {}, [])
def test_a_document_is_read_from_a_cargo_that_ended_well(
    status: int, document: object, where: list[str]
) -> None:
    """An object is the answer; any other value, and any failure, is refused."""
    got = answered(status, json.dumps(document).encode(), where)
    if status != 0:
        spelled = " ".join([
            "cargo metadata --no-deps --format-version 1 --locked",
            *where,
        ])
        assert got == (None, [f"{spelled} exited {status}"], [status])
    elif isinstance(document, dict):
        assert got == (document, [], [])
    else:
        assert got == (None, ["cargo metadata is not a JSON object"], [1])


@given(st.binary() | st.text().map(str.encode))
@example(b'{"a": 1, "a": 2}')
def test_bytes_that_are_no_document_are_refused(printed: bytes) -> None:
    """What the belt's reader refuses, or reads as no object, is never read."""
    document = outcome(lambda: decoded.load_json(printed))
    returned, said, statuses = answered(0, printed, [])
    if isinstance(document, findings.RefusedError):
        want = (None, ["cargo metadata did not give JSON"], [1])
        assert (returned, said, statuses) == want
    elif isinstance(document, dict):
        assert (returned, said) == (document, [])
    else:
        want = (None, ["cargo metadata is not a JSON object"], [1])
        assert (returned, said, statuses) == want


@given(st.data(), WORKSPACES, EDGES, TREE_TARGETS)
def test_the_packages_built_are_the_ones_cargo_builds(
    draws: st.DataObject, workspace: Workspace, edges: str, target: str
) -> None:
    """T; with no package asked for, none."""
    members = workspace.members
    asked = (
        draws.draw(st.lists(st.sampled_from(members), unique=True)) if members else []
    )

    def cargo(call: Call) -> Answer:
        assert (call.after("-e"), call.after("--target")) == (edges, target)
        return Answer(out=workspace.tree(asked, edges, target).encode())

    with answering(cargo):
        listed = cargo_workspace.tree([each.name for each in asked], edges, target)
    want = workspace.built(asked, edges, target)
    assert cargo_workspace.built(workspace.packages, listed) == [
        package for package in workspace.packages if package.id in want
    ]


# Lines that are a crate's, nearly one, and none.
LINES = st.sampled_from([
    "a v1.0.0",
    "a v1.0.0 (*)",
    "a v1.0.0 (/w/a)",
    "b v0.1.0 (proc-macro)",
    "a 1.0.0",
    "[dev-dependencies]",
    "",
]) | st.text(max_size=8)


@given(STATUS, st.lists(LINES).map("\n".join).map(str.encode) | st.binary())
@example(0, b"\xff")
def test_a_tree_is_read_whole_or_refused(status: int, printed: bytes) -> None:
    """L, each line of what is read a crate's, and each crate one of them."""
    with answering(lambda _: Answer(status, printed)):
        listed = outcome(lambda: cargo_workspace.tree(["a"], "normal", "all"))
    if isinstance(listed, findings.RefusedError):
        assert listed.status == (status or 1)
        return
    assert status == 0
    text = printed.decode().replace("\r\n", "\n")
    lines = {line.removesuffix(" (*)") for line in text.split("\n") if line}
    words = [line.split()[:2] for line in lines]
    assert listed == Counter((name, version[1:]) for name, version in words)


class Crate(NamedTuple):
    """A package of cargo's metadata, and which it is of those of its pair."""

    name: str
    version: str
    at: int


PAIRS = st.tuples(st.sampled_from("ab"), st.sampled_from(["1.0.0", "2.0.0"]))


@given(st.lists(PAIRS), st.dictionaries(PAIRS, st.integers(0, 3)))
def test_crates_of_one_pair_are_built_together_or_refused(
    pairs: list[tuple[str, str]], printed: dict[tuple[str, str], int]
) -> None:
    """J, a pair the tree alone holds passed over."""
    packages = [Crate(name, version, at) for at, (name, version) in enumerate(pairs)]
    found = outcome(lambda: cargo_workspace.built(packages, Counter(printed)))
    unclear = [
        f"{name}@{version}"
        for name, version in pairs
        if printed.get((name, version), 0) not in {0, pairs.count((name, version))}
    ]
    if isinstance(found, findings.RefusedError):
        assert str(found).startswith(f"cargo does not tell which {unclear[0]} is built")
        return
    assert not unclear
    assert found == [p for p in packages if printed.get((p.name, p.version))]
