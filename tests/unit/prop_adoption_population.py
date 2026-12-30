"""adoption_population.py's obligations, on rosters nobody wrote down.

The properties of `test_adoption_population.py`'s fixed rows (#1548),
over generated population documents:

- Invariance (V): every member owes `ci`, `dependencies`, `deep-tests`
  and `records`, and none owes `audit`; a member that is not the canon
  owes `public-api` and `own-audits`; a public one owes `scorecard`
  and `dependency-review`, a private one never does;
  `source-attest` is owed exactly when the member is on the source
  track, `release` and `publish` exactly when it has released.
- Invariance (V): the walk names a gap exactly where a member it could
  read has no workflow that meets what it owes and no dated row excuses
  it; a member it could not read is judged by nothing; and the order of
  the members never changes what it names.
- Refusal (R): whatever bytes stele prints, `load` returns a population
  or raises the one refusal, `findings.RefusedError`, never anything
  else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING, NamedTuple, TypedDict

from hypothesis import example, given
from hypothesis import strategies as st

from belt import adoption_population as ap
from belt import audit_adoption, findings
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Sequence


class MemberDoc(TypedDict):
    """One member as stele's population document carries it."""

    repo: str
    tracks: list[str]
    visibility: str
    releaseTags: bool


REPO = st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True)
TRACKS: st.SearchStrategy[list[str]] = st.lists(
    st.sampled_from(["source", "build", "dependency", "x"]), max_size=3
)
VISIBILITY: st.SearchStrategy[str] = st.sampled_from(["public", "private", "internal"])
MEMBER: st.SearchStrategy[MemberDoc] = st.builds(
    MemberDoc,
    repo=REPO,
    tracks=TRACKS,
    visibility=VISIBILITY,
    releaseTags=st.booleans(),
)


def repo_of(member: MemberDoc) -> str:
    """Name the member, its key among the members.

    Returns:
        Its repository.

    """
    return member["repo"]


MEMBERS: st.SearchStrategy[list[MemberDoc]] = st.lists(
    MEMBER, min_size=1, max_size=6, unique_by=repo_of
)


def dumped(value: object) -> bytes:
    """Serialise a value as JSON.

    Returns:
        The document.

    """
    return json.dumps(value).encode()


def document(members: Sequence[object]) -> bytes:
    """Wrap members in a population document.

    Returns:
        The document, serialised.

    """
    doc: dict[str, object] = {
        "members": members,
        "reconciliation": {"undeclared": [], "unlisted": []},
    }
    return json.dumps(doc).encode()


# Membership derives the obligations.
@given(st.tuples(MEMBER, st.booleans()))
def test_what_a_member_owes(case: tuple[MemberDoc, bool]) -> None:
    """Each artifact owed exactly when its condition holds."""
    member, is_canon = case
    canon = member["repo"] if is_canon else f"{member['repo']}-canon"
    owed = {
        artifact for artifact, _ in ap.obligations(ap.Member.of(member, "m"), canon)
    }
    assert {"ci", "dependencies", "deep-tests", "records"} <= owed
    assert "audit" not in owed
    assert ("public-api" in owed) == (not is_canon)
    assert ("own-audits" in owed) == (not is_canon)
    public = member["visibility"] != "private"
    assert ("scorecard" in owed) == public
    assert ("dependency-review" in owed) == public
    assert ("source-attest" in owed) == ("source" in member["tracks"])
    assert ("release" in owed) == member["releaseTags"]
    assert ("publish" in owed) == member["releaseTags"]


# What stands in the opt-out file for a member's artifact, and whether it
# excuses it: a row has a date and a reason.
ROW: st.SearchStrategy[tuple[str, bool]] = st.sampled_from([
    ("{repo} {artifact} 2026-08-21 not yet", True),
    ("{repo}\t{artifact}  2026-08-21\tx", True),
    ("{repo} {artifact} 2026-08-21", False),
    ("{repo} {artifact} 2026-08-21 ", False),
    ("{repo} {artifact} soon, for a reason", False),
    ("# {repo} {artifact} 2026-08-21 why", False),
    ("x{repo} {artifact} 2026-08-21 why", False),
    ("{repo} {artifact}x 2026-08-21 why", False),
])


class Seen(NamedTuple):
    """What the walk read, and what it then owes."""

    workflows: dict[str, set[str]]
    rows: list[str]
    checked: int
    gaps: list[str]


@st.composite
def seen(draw: st.DrawFn, members: list[MemberDoc], canon: str) -> Seen:
    """Draw each member's workflows, or none read, and the opt-out rows.

    Returns:
        Them, and the gaps they leave in the members' order.

    """
    workflows: dict[str, set[str]] = {}
    rows: list[str] = []
    checked = 0
    gaps: list[str] = []
    for member in sorted(members, key=repo_of):
        repo = member["repo"]
        owed = ap.obligations(ap.Member.of(member, "m"), canon)
        unread = draw(st.sampled_from([False, False, True]))
        present = draw(st.sets(st.just("other.yml"), max_size=1))
        for artifact, names in owed:
            met = draw(st.booleans())
            if met:
                present.add(draw(st.sampled_from(names)))
            row, excuses = draw(st.just(("", False)) | ROW)
            if row:
                rows.append(row.format(repo=repo, artifact=artifact))
            if not (met or excuses or unread):
                gaps.append(
                    f"{repo}: missing {artifact} (no workflow named"
                    f" {'|'.join(names)}) and no opt-out row"
                )
        if not unread:
            workflows[repo] = present
            checked += len(owed)
    return Seen(workflows, draw(st.permutations(rows)), checked, gaps)


@given(data=st.data(), members=MEMBERS, is_canon=st.booleans())
def test_a_gap_is_what_nothing_meets_and_no_row_excuses(
    data: st.DataObject, members: list[MemberDoc], *, is_canon: bool
) -> None:
    """Every gap, in one order whatever the members', and what was checked."""
    canon = members[0]["repo"] if is_canon else "no-member-of-this-name"
    read = data.draw(seen(members, canon))
    pop = ap.load(document(data.draw(st.permutations(members))))
    walk = audit_adoption.Walk()
    walk.judge(pop, read.workflows, canon, read.rows)
    assert (walk.checked, walk.gaps) == (read.checked, read.gaps)


def damaged(member: MemberDoc, field: str, value: object) -> object:
    """Put any value in one field of a member.

    Returns:
        The member, that field no longer what stele prints.

    """
    return {**member, field: value}


# A member with one field of any shape, and such a reconciliation.
NEAR: st.SearchStrategy[object] = st.builds(
    damaged,
    MEMBER,
    st.sampled_from(["repo", "tracks", "visibility", "releaseTags"]),
    JSON,
)
NAMES: st.SearchStrategy[object] = st.lists(REPO, max_size=2) | JSON
RECONCILED: st.SearchStrategy[object] = st.fixed_dictionaries({
    "undeclared": NAMES,
    "unlisted": NAMES,
})


# Any document is read or refused by name.
@given(
    st.one_of(
        JSON.map(dumped),
        st.lists(st.one_of(MEMBER, NEAR, JSON), max_size=3).map(document),
        st.fixed_dictionaries({
            "members": st.lists(MEMBER, max_size=1),
            "reconciliation": RECONCILED | JSON,
        }).map(dumped),
        st.binary(max_size=40),
    )
)
@example(document([{"repo": "a", "tracks": []}]))
def test_population_or_refusal(printed: bytes) -> None:
    """A population that names someone, or the refusal."""
    try:
        pop = ap.load(printed)
    except findings.RefusedError:
        return
    assert pop.members or pop.undeclared or pop.unlisted
