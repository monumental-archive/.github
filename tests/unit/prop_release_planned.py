"""release_planned.py's judgement, on release commits nobody wrote (#3653).

Each example is a real history whose HEAD carries a drawn message:

- V: a release lands clean exactly when its message holds one `Planned-At:`
  line and that line names HEAD's own parent; `planned` mode writes `true`
  exactly when it holds any.
- V: a plan elsewhere is refused with the number of commits between it and the
  parent, or as a commit the checkout does not hold.
- R: no line, more than one, one that is not a full sha, a HEAD with no parent
  and a branch with no commit each end in the sentence for it, two at once
  where both are so.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import release_planned
from tests.support import histories
from tests.support.ended import Ended, ended
from tests.support.workflow_command import read_back

TASK = "lint:release-planned"
KEY = "Planned-At:"
ABSENT = "0" * 40
# A line of a message, as a person or a tool writes one: any text on one line.
TEXT = st.text(
    st.characters(blacklist_characters="\0\n", blacklist_categories=["Cs"]), max_size=12
)
# How a trailer's line spells the sha it holds; the first alone is the one read.
SPELT = st.sampled_from([
    "Planned-At: {}",
    "Planned-At:{}",
    "Planned-At:  {}",
    "Planned-At: {}\r",
    "Planned-At: {}a",
    "Planned-At: x{}",
])
OTHER = st.sampled_from([" Planned-At: {}", "planned-at: {}", "> Planned-At: {}"])
# Where a plan was made: so many commits before HEAD, or nowhere here.
PLACE = st.one_of(st.none(), st.integers(1, 5))
LINE = st.tuples(st.one_of(SPELT, OTHER), PLACE)
READ = "Planned-At: {}"
# A run that says nothing in its log.
CLEAN = (0, "", "")
MODE = st.sampled_from([[], ["planned"]])


class Release(NamedTuple):
    """A HEAD as drawn: the commits before it, and its message's lines."""

    before: int
    lines: list[tuple[str, int | None]]
    text: str


RELEASE = st.builds(
    Release,
    st.integers(0, 4),
    st.one_of(
        st.lists(LINE, max_size=2),
        PLACE.map(lambda place: [(READ, place)]),
    ),
    TEXT,
)


class Head(NamedTuple):
    """The release commit made: the commits before it, its lines, their shas."""

    older: list[str]
    lines: list[str]
    planned: list[str]


def planted(history: histories.History, drawn: Release) -> Head:
    """Commit the release on its history, each line planning at its commit.

    Returns:
        What was made.

    """
    chain = [
        histories.Commit(parents=(place - 1,) if place else ())
        for place in range(drawn.before)
    ]
    older = history.commit(*chain) if chain else []
    planned = [
        older[-place] if place is not None and place <= drawn.before else ABSENT
        for _, place in drawn.lines
    ]
    lines = [
        spelt.format(sha) for (spelt, _), sha in zip(drawn.lines, planned, strict=True)
    ]
    message = "\n".join(["chore: release", "", drawn.text, *lines]).encode()
    [head] = history.commit(histories.Commit(message, parents=tuple(older[-1:])))
    history.refs({"HEAD": head})
    return Head(older, lines, planned)


def said(
    history: histories.History, argv: list[str]
) -> tuple[Ended, list[tuple[str, str]]]:
    """Run the command in the history, as a step that has an output file.

    Returns:
        How it ended, and each output it wrote.

    """
    outputs = history.root / "outputs"
    outputs.write_text("")
    with histories.standing(history.root, {"GITHUB_OUTPUT": str(outputs)}):
        got = ended(TASK, lambda: release_planned.main(argv))
    return got, read_back(outputs.read_text())


def unlisted(place: int | None, before: int) -> str:
    """Word how many commits a plan made `place` commits back would miss.

    Returns:
        The words the refusal opens its detail with.

    """
    if place is None or place > before:
        return f"commits ({ABSENT} is not in this checkout)"
    return "1 commit" if place - 1 == 1 else f"{place - 1} commits"


@given(RELEASE, MODE)
@example(Release(3, [(READ, 1)], ""), [])
@example(Release(3, [(READ, 2)], ""), [])
@example(Release(0, [(READ, None)], ""), [])
def test_a_release_lands_where_it_was_planned(drawn: Release, argv: list[str]) -> None:
    """Clean on its parent; else refused with what would ship unlisted."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        made = planted(history, drawn)
        got, assigned = said(history, argv)
    held = [line for line in [drawn.text, *made.lines] if line.startswith(KEY)]
    if argv:
        assert (got, assigned) == (CLEAN, [("release", "true" if held else "false")])
        return
    if not held:
        why = "HEAD carries no Planned-At trailer, not a release commit"
        assert got == (0, f"{TASK}: {why}, skipped\n", "")
        return
    whole = [
        (sha, place)
        for (spelt, place), sha in zip(drawn.lines, made.planned, strict=True)
        if spelt == READ
    ]
    unread = len(held) != 1 or not whole
    assert ("Planned-At trailer is not one full commit sha:" in got.err) == unread
    assert ("HEAD has no parent in this checkout" in got.err) == (not made.older)
    if unread or not made.older:
        assert (got.status, got.out) == (1, "")
        return
    [(sha, place)] = whole
    if place == 1:
        lands = f"the release lands on {sha}, where it was planned"
        assert got == (0, f"{TASK}: {lands}\n", "")
        return
    assert (got.status, got.out) == (1, "")
    assert f"planned at {sha} but lands on {made.older[-1]}:" in got.err
    count = unlisted(place, drawn.before)
    assert f"\n  {count} would ship without release notes;\n" in got.err


@given(MODE)
def test_a_branch_with_no_commit_is_no_release(argv: list[str]) -> None:
    """The skip, by name; or `false`, for the plan job."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        got, assigned = said(history, argv)
    if argv:
        assert (got, assigned) == (CLEAN, [("release", "false")])
    else:
        assert (got, assigned) == ((0, f"{TASK}: no HEAD commit, skipped\n", ""), [])
