"""burn_records.py, on any release listing the forge gives.

The properties of `test_burn_records.py`'s fixed rows (#3649):

- V: `tags` says the drafts whose notes carry a burn's marker, in the
  forge's order, on the one line and in the one output; a rehearsal, a
  release in flight and a published release are none.
- V: `fix-forward` edits exactly the pending burns that a version
  published above them fixed, naming the lowest one, and changes no
  other character of the notes. An edit the forge refuses ends the run
  with its status.
- R: any answer to the listing ends in a status and the belt's words,
  never with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import operator
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import workflow_command
from belt.release import burn_records, record_draft
from tests.support import answering, prop_gh
from tests.support.ended import ended
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

TASK = "burn-records"
BURN = "<!-- draft-record: burn -->"
OTHERS = ("<!-- draft-record: rehearsal -->", "<!-- draft-record: audit-probe -->")
PENDING = "- Fixed forward in: pending"
# A small pool of versions, so that burns and releases meet, a number
# that a text order gets wrong among them.
NUMBERS = st.tuples(st.integers(0, 1), st.integers(0, 2), st.sampled_from([0, 2, 10]))
# A tag git allows that is no `vX.Y.Z`.
OTHER_TAG = st.sampled_from([
    "next",
    "v1.0",
    "v1.0.0-rc.1",
    "1.0.0",
    "xv1.0.0",
    "v1.a.0",
])
# Text of a release's notes, its line breaks as a browser writes them.
WORDS = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=12)


class Release(NamedTuple):
    """One drawn release."""

    # Its version; None for a tag that is not one.
    version: tuple[int, int, int] | None
    tag: str
    draft: bool
    prerelease: bool
    notes: str | None

    @property
    def burned(self) -> bool:
        """Whether it is the record of a burn."""
        return self.draft and self.notes is not None and BURN in self.notes

    @property
    def pending(self) -> bool:
        """Whether its notes hold a line that still waits for a fix."""
        lines = (self.notes or "").split("\n")
        return any(line.startswith(PENDING) for line in lines)

    def row(self) -> dict[str, object]:
        """Write it as the forge lists it.

        Returns:
            One row of the listing.

        """
        return {
            "tag_name": self.tag,
            "draft": self.draft,
            "prerelease": self.prerelease,
            "body": self.notes,
        }


def noted(marker: str, before: str, fixed: str, after: str) -> str:
    """Write a record above a release's own notes.

    Returns:
        The notes.

    """
    return f"{marker}\n{before}\n{fixed}\r\n{after}"


NOTES = st.none() | st.builds(
    noted,
    st.sampled_from([BURN, BURN, *OTHERS, ""]),
    WORDS,
    st.sampled_from([
        PENDING,
        f"{PENDING} — no fix had been cut",
        "- Fixed forward in: v9.9.9",
        "",
    ]),
    WORDS,
)


def versioned(numbers: tuple[int, int, int]) -> tuple[tuple[int, int, int], str]:
    """Tag a version.

    Returns:
        The version and its tag.

    """
    return numbers, "v{}.{}.{}".format(*numbers)


def untagged(tag: str) -> tuple[None, str]:
    """Take a tag that says no version.

    Returns:
        No version, and the tag.

    """
    return None, tag


TAGS: st.SearchStrategy[tuple[tuple[int, int, int] | None, str]] = st.one_of(
    NUMBERS.map(versioned), OTHER_TAG.map(untagged)
)


# Whether a release is a draft and a prerelease, with its notes: a burn that
# waits for a fix and a published release often, so that they meet.
SHAPE: st.SearchStrategy[tuple[tuple[bool, bool], str | None]] = st.one_of(
    st.tuples(
        st.just((True, False)),
        st.builds(noted, st.just(BURN), WORDS, st.just(PENDING), WORDS),
    ),
    st.tuples(st.just((False, False)), NOTES),
    st.tuples(st.tuples(st.booleans(), st.booleans()), NOTES),
)


def draw_releases(draw: st.DrawFn) -> list[Release]:
    """Draw a repository's releases, no tag twice.

    Returns:
        The releases, in the forge's order.

    """
    tags = draw(st.lists(TAGS, max_size=6, unique_by=operator.itemgetter(1)))
    drawn = [(version, tag, *draw(SHAPE)) for version, tag in tags]
    return [
        Release(version, tag, draft, prerelease, notes)
        for version, tag, (draft, prerelease), notes in drawn
    ]


RELEASES = st.composite(draw_releases)()
ROW: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "tag_name": st.just("v1.0.0") | JSON,
        "draft": st.booleans() | JSON,
        "prerelease": st.booleans() | JSON,
        "body": st.just(noted(BURN, "", PENDING, "")) | JSON,
    },
)


def sent(call: answering.Call) -> bytes:
    """Read what a call was given on its input.

    Returns:
        The bytes.

    """
    assert isinstance(call.stdin, bytes)
    return call.stdin


def ran(
    mode: str, answer: answering.Answer, edits: int = 0, *, stated: bool = True
) -> tuple[int, str, str, dict[str, bytes], list[tuple[str, str]]]:
    """Run one mode over a listing, each edit ending in `edits`.

    Returns:
        The status, both streams, each release's new notes by its tag,
        and what the step's outputs hold.

    """

    def forge(call: answering.Call) -> answering.Answer:
        return answer if call.argv[1] == "api" else answering.Answer(edits)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering.answering(forge) as tools,
    ):
        outputs = Path(scratch) / "outputs"
        patched.setenv("REPO", "org/repo")
        patched.setenv("GITHUB_OUTPUT", str(outputs) if stated else "")
        said = ended(TASK, lambda: burn_records.main([mode]))
        written = outputs.read_bytes().decode() if outputs.exists() else ""
    edits_made = tools.calls[1:]
    edited = {call.argv[3]: sent(call) for call in edits_made}
    assert all(
        call.argv[4:] == ["--repo", "org/repo", "--notes-file", "-"]
        for call in edits_made
    )
    return said.status, said.out, said.err, edited, read_back(written)


def lowest_above(burn: Release, releases: list[Release]) -> str | None:
    """Answer the release that fixed a burn, from its definition.

    Returns:
        Its tag; None where none was published above the burn.

    """
    above = sorted(
        release.version
        for release in releases
        if release.version is not None
        and burn.version is not None
        and not release.draft
        and not release.prerelease
        and release.version > burn.version
    )
    return versioned(above[0])[1] if above else None


@given(releases=RELEASES, stated=st.booleans())
def test_the_burned_tags_are_the_burn_records(
    *, releases: list[Release], stated: bool
) -> None:
    """Every one, in order, and in the step's outputs where it has them."""
    rows: list[object] = [release.row() for release in releases]
    listing = answering.Answer(0, json.dumps([rows]).encode())
    burned = ",".join(release.tag for release in releases if release.burned)
    output = [("tags", burned)] if stated else []
    said = ran("tags", listing, stated=stated)
    assert said == (0, f"{workflow_command.plain(burned)}\n", "", {}, output)


@given(RELEASES, st.sampled_from([0, 0, 1, 4]))
def test_each_pending_burn_names_its_fix(releases: list[Release], edits: int) -> None:
    """The lowest version above it, and no other line changed."""
    rows: list[object] = [release.row() for release in releases]
    listing = answering.Answer(0, json.dumps([rows]).encode())
    status, out, err, edited, _ = ran("fix-forward", listing, edits)
    pending = [release for release in releases if release.burned and release.pending]
    fixed = {burn.tag: tag for burn in pending if (tag := lowest_above(burn, releases))}
    if edits and fixed:
        # The first refused edit ends the run.
        assert list(edited) == list(fixed)[:1]
        assert status == edits
        assert err == (
            f"{TASK}: could not complete the record of org/repo@{next(iter(fixed))}\n"
        )
        return
    assert (status, err) == (0, "")
    assert list(edited) == list(fixed)
    assert out.count("\n") == len(pending)
    for burn in pending:
        if burn.tag not in fixed:
            assert f"org/repo@{burn.tag} stays pending" in out
            continue
        assert f"org/repo@{burn.tag} fixed forward in {fixed[burn.tag]}\n" in out
        lines = (burn.notes or "").split("\n")
        at = next(n for n, line in enumerate(lines) if line.startswith(PENDING))
        ending = "\r" if "\r" in lines[at] else ""
        rest = lines[at].partition("\r")[2]
        lines[at] = f"{record_draft.FIXED_IN}{fixed[burn.tag]}{ending}{rest}"
        assert edited[burn.tag].decode() == "\n".join(lines)


@given(
    st.lists(ROW | JSON, max_size=3),
    st.data(),
    st.sampled_from(["tags", "fix-forward"]),
)
def test_any_listing_ends_by_name(
    rows: list[object], data: st.DataObject, mode: str
) -> None:
    """A status and words, whatever the forge printed."""
    answer = data.draw(prop_gh.answers(prop_gh.paged(st.just(rows))))
    status, _, err, _, _ = ran(
        mode, answering.Answer(answer.status, answer.out, answer.err)
    )
    assert status in {0, 1}
    assert (f"{TASK}: " in err) == bool(status)
    if answer.status:
        assert status == 1
