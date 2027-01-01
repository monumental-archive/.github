"""canon_lag.py, on tags, commits and trees nobody wrote (#3668).

The tags and the commits are what git and GitHub answer, and the tree is
another repository's. All are drawn, and so is how each command ends.

- V: `canon_tags` gives each `v*` tag once, in version order, and
  nothing else a listing holds.
- V: `references` gives the version of every pin, `ref:` and preset a
  tree has, file by file, and none of another repository's.
- V: `age` is the time since the commit, None for one ahead of the clock
  or a call that failed; `measure` ages each stale version by the
  earliest tag newer than it, and names each it could not age.
- R: whatever GitHub answers, an age, None or the one refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import canon_lag, clock, decoded
from tests.support import answering, git_lists, prop_gh
from tests.support.prop_json import JSON

CANON = "acme/.github"
SHA = "0" * 40
NUMBERS = st.lists(st.integers(0, 120), min_size=1, max_size=4).map(tuple)


def tag_of(numbers: tuple[int, ...]) -> str:
    """Write a version.

    Returns:
        The tag.

    """
    return f"v{'.'.join(map(str, numbers))}"


def numbers_of(tag: str) -> tuple[int, ...]:
    """Read a version back.

    Returns:
        Its numbers, which order it.

    """
    return tuple(map(int, tag.removeprefix("v").split(".")))


STATUS = st.sampled_from([0, 0, 0, 1, 128])
# A ref the listing holds that is no release of the canon's.
OTHER_REF = st.sampled_from([
    "refs/tags/v1.0.0^{}",
    "refs/tags/v2-rc.1",
    "refs/tags/release",
    "refs/heads/v3x",
])


@given(st.sets(NUMBERS, max_size=6), st.lists(OTHER_REF, max_size=2), STATUS, st.data())
def test_the_tags_in_version_order(
    versions: set[tuple[int, ...]], others: list[str], status: int, data: st.DataObject
) -> None:
    """Each release tag, oldest first; None where git could not list them."""
    refs = [*(f"refs/tags/{tag_of(v)}" for v in versions), *others]
    listing = "".join(f"{SHA}\t{ref}\n" for ref in data.draw(st.permutations(refs)))
    with answering.answering(
        lambda _: answering.Answer(status, listing.encode())
    ) as tools:
        found = canon_lag.canon_tags(CANON, {"A": "1"})
    assert found == (None if status else [tag_of(v) for v in sorted(versions)])
    assert [call.env for call in tools.calls] == [{"A": "1"}]


@given(st.binary(max_size=30))
@example(b"x\trefs/tags/v" + b"9" * 4301 + b"\nx\trefs/tags/v1\n")
def test_any_listing_is_tags_or_a_refusal(listing: bytes) -> None:
    """Bytes that are not UTF-8 are the one refusal."""
    with answering.answering(lambda _: answering.Answer(out=listing)):
        try:
            found = canon_lag.canon_tags(CANON)
        except decoded.UndecodableError:
            return
    assert found is not None
    assert all(canon_lag.TAGGED.fullmatch(tag) for tag in found)


# The references: a file's lines, each with the versions it adds.
class Line(NamedTuple):
    """One line of a YAML file: what yq answers for it, and what it refers to."""

    text: str
    uses: str | None = None
    comment: str = ""
    pinned: str | None = None
    refs: tuple[str, ...] = ()


VERSION = NUMBERS.map(tag_of)


def a_pin(owner: str, ver: str, more: str) -> Line:
    """Write a `uses` with its version comment.

    Returns:
        The line; it refers to the canon where `owner` is it.

    """
    uses = f"{owner}/x.yml@{SHA}"
    comment = f"{ver}{more}"
    named = ver if owner == CANON and ver else None
    return Line(f"    uses: {uses} # {comment}", uses, comment, named)


def a_ref(blank: str, ver: str, more: str) -> Line:
    """Write a lefthook remote's `ref`, with what follows on its line.

    Returns:
        The line; it is a reference where the file names the canon.

    """
    return Line(f"{blank}ref:{blank}{ver}{more}", refs=(ver, *more.split()[1:]))


LINE = st.one_of(
    st.builds(
        a_pin,
        st.sampled_from([CANON, CANON, "acme/Xgithub"]),
        VERSION | st.just(""),
        st.sampled_from(["", " # note"]),
    ),
    st.builds(
        a_ref,
        st.sampled_from(["", " ", "\t"]),
        VERSION,
        st.sampled_from([
            "",
            " # v9.9",
        ]),
    ),
    st.sampled_from([
        Line("ref: main"),
        Line("a: ref v1.2.3"),
        Line(f"  git_url: https://github.com/{CANON}"),
        Line(f"  git_url: https://github.com/{CANON}"),
    ]),
)
FILE = st.lists(LINE, max_size=5)


def yq(lines: list[Line]) -> bytes:
    """Answer as yq does for every `uses` of a file.

    Returns:
        The one line it prints.

    """
    records = [
        {
            "line": at,
            "column": line.text.index(line.uses) + 1,
            "style": "",
            "start": at,
            "path": f"jobs/j{at}",
            "uses": line.uses,
            "comment": line.comment,
            "holder": {"uses": line.uses},
        }
        for at, line in enumerate(lines, start=1)
        if line.uses is not None
    ]
    return json.dumps({"workflow": True, "uses": records}).encode()


def of_yaml(name: str, lines: list[Line]) -> list[tuple[str, str]]:
    """Name a YAML file's references: its pins, then its refs.

    Returns:
        Each with its version.

    """
    pins = [(name, line.pinned) for line in lines if line.pinned is not None]
    if not any(f"github.com/{CANON}" in line.text for line in lines):
        return pins
    return [*pins, *((name, ver) for line in lines for ver in line.refs)]


PRESET = st.tuples(st.sampled_from([CANON, "acme/Xgithub"]), VERSION | st.just("main"))


@given(FILE, FILE, st.lists(PRESET, max_size=3))
def test_every_reference_of_a_tree_is_read(
    first: list[Line], second: list[Line], presets: list[tuple[str, str]]
) -> None:
    """Each YAML file's in git's order, then the presets."""
    files = {"a.yml": first, "lefthook.yml": second}
    config = json.dumps({"extends": [f"github>{who}#{ver}" for who, ver in presets]})
    served = iter(files.values())

    def answer(call: answering.Call) -> answering.Answer:
        if call.program == "yq":
            return answering.Answer(out=yq(next(served)))
        held = files if "*.yml" in call.argv else ["renovate.json"]
        return git_lists.listed(call, held)

    with (
        tempfile.TemporaryDirectory() as top,
        answering.answering(answer),
    ):
        root = Path(top)
        for name, lines in files.items():
            (root / name).write_text("".join(f"{line.text}\n" for line in lines))
        (root / "renovate.json").write_text(config)
        found = canon_lag.references(CANON, root)
    assert found == [
        *of_yaml("a.yml", first),
        *of_yaml("lefthook.yml", second),
        *(("renovate.json", v) for who, v in presets if who == CANON and v != "main"),
    ]


# The age.
def dated(date: object) -> bytes:
    """Answer as GitHub does for a commit.

    Returns:
        Its JSON.

    """
    return json.dumps({"commit": {"committer": {"date": date}}}).encode()


def between(before: datetime, after: datetime, at: datetime) -> set[int | None]:
    """Give every age a commit can have, read between two times.

    Returns:
        The whole seconds, None for a time ahead of the clock.

    """
    first, last = (int((now - at).total_seconds()) for now in (before, after))
    return {seconds if seconds >= 0 else None for seconds in range(first, last + 1)}


NEAR = st.integers(-3 * canon_lag.GRACE, 3 * canon_lag.GRACE).map(
    lambda ago: datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=ago)
)
FAR = st.datetimes().map(lambda at: at.replace(microsecond=0, tzinfo=UTC))


@given(NEAR | FAR, STATUS)
def test_an_age_is_the_time_since_the_commit(at: datetime, status: int) -> None:
    """Whole seconds; None ahead of the clock, or where the call failed.

    The read is the subject, so the clock runs, and is read before and after.
    """
    stamp = at.isoformat().replace("+00:00", "Z")
    answer = answering.Answer(status, dated(stamp))
    before = datetime.now(UTC)
    with answering.answering(lambda _: answer):
        seconds = canon_lag.age(CANON, "v1.0.0")
    after = datetime.now(UTC)
    assert seconds in ({None} if status else between(before, after, at))


COMMIT: st.SearchStrategy[bytes] = st.one_of(
    st.one_of(JSON, st.text(max_size=20)).map(dated),
    st.dictionaries(st.just("commit"), JSON).map(json.dumps).map(str.encode),
    prop_gh.single(JSON),
)


@given(prop_gh.answers(COMMIT))
def test_any_answer_is_an_age_or_a_refusal(answer: answering.Answer) -> None:
    """A commit that does not read is the reader's refusal; a failure is None."""
    given_answer = answering.Answer(answer.status, answer.out, answer.err)
    with answering.answering(lambda _: given_answer):
        try:
            seconds = canon_lag.age(CANON, "v1.0.0")
        except decoded.UndecodableError:
            assert answer.status == 0
            return
    assert seconds is None or (seconds >= 0 and answer.status == 0)


# The moment the clock is stopped at: only an age from it is judged.
NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)
# How a tag's commit answers: so many seconds ago, a failure, or no date.
COMMITTED: st.SearchStrategy[int | str | None] = st.one_of(
    st.integers(-canon_lag.GRACE, 3 * canon_lag.GRACE),
    st.sampled_from([canon_lag.GRACE, canon_lag.GRACE - 1, None, "never"]),
)


@given(
    st.dictionaries(VERSION, COMMITTED, max_size=5).flatmap(
        lambda when: st.tuples(
            st.just(when), st.sets(st.sampled_from([*when, "v0.0.0.0.1"]))
        )
    )
)
# A successor committed one second ahead of the clock.
@example(({"v0": 0, "v0.0": -1}, {"v0"}))
def test_a_stale_version_is_aged_by_its_successor(
    drawn: tuple[dict[str, int | str | None], set[str]],
) -> None:
    """The oldest age, the grace, and each version that has no age."""
    when, asked = drawn
    tags = sorted(when, key=numbers_of)

    def answer(call: answering.Call) -> answering.Answer:
        ago = when[call.argv[2].rpartition("/")[2]]
        if ago is None:
            return answering.Answer(status=1)
        if isinstance(ago, str):
            return answering.Answer(out=dated(ago))
        at = NOW - timedelta(seconds=ago)
        return answering.Answer(out=dated(at.strftime(canon_lag.STAMP)))

    with pytest.MonkeyPatch.context() as patched, answering.answering(answer):
        patched.setattr(clock, "now", lambda: NOW)
        measured = canon_lag.measure(CANON, tags, asked)
    ages: list[int] = []
    unread: list[str] = []
    for version in sorted(asked, key=numbers_of):
        newer = tags[tags.index(version) + 1 :] if version in tags else []
        if not newer:
            unread.append(rf"{re.escape(version)}\(no successor tag resolved\)")
            continue
        ago = when[newer[0]]
        if isinstance(ago, int) and ago >= 0:
            ages.append(ago)
            continue
        why = ": commit\\.committer\\.date: .*" if isinstance(ago, str) else ""
        where = re.escape(f"age lookup failed: repos/{CANON}/commits/{newer[0]}")
        unread.append(rf"{re.escape(version)}\({where}{why}\)")
    assert len(measured.unmeasured) == len(unread)
    for said, want in zip(measured.unmeasured, unread, strict=True):
        assert re.fullmatch(want, said)
    assert measured.oldest == max(ages, default=0)
    assert measured.past == (measured.oldest >= canon_lag.GRACE)
