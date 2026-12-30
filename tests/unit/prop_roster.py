"""roster.py's reconciliation, on policies and listings nobody wrote down.

The properties of `test_roster.py`'s fixed rows (#3667). What comes from
outside is the policy file, what git says of it, and the listing a token
returned.

- The members are the names the policy lists, whatever else it holds; any
  other document, and a policy git does not track, is a refusal with the
  roster's own status, never an empty roster.
- A listing reconciles exactly where its names are the roster's, in any
  order and any number of times, and each name on one side alone is a
  finding of its own.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, roster, tracked
from belt.stele_findings import POLICY
from tests.support import git_lists, prop_gh
from tests.support.answering import answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

NAME = st.text(min_size=1, max_size=5)
MEMBER: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"repo": NAME}, optional={"note": JSON}
)


def policy(members: object, beside: object = None) -> dict[str, object]:
    """Write a policy whose population lists `members`.

    Returns:
        The document.

    """
    population: dict[str, object] = {"repositories": members, "note": beside}
    return {"population": population, "note": beside}


DOCUMENT: st.SearchStrategy[object] = st.one_of(
    st.builds(policy, st.lists(MEMBER, max_size=4), JSON),
    st.builds(policy, st.lists(MEMBER | JSON, max_size=3) | JSON),
    st.fixed_dictionaries({"population": JSON}),
    JSON,
)


def listed(content: bytes | None) -> set[str] | None:
    """Read the names of a policy file.

    Returns:
        The names; None where there is no policy there, or it names none.

    """
    if content is None:
        return None
    match outcome(lambda: decoded.load_json(content)):
        case {"population": {"repositories": [*members]}}:
            names = [
                member.get("repo") if decoded.is_object(member) else None
                for member in members
            ]
            return set(names) if names and decoded.is_strings(names) else None
        case _:
            return None


@given(
    st.sampled_from([0, 0, 0, 1, 128]),
    st.none() | prop_gh.single(DOCUMENT) | st.binary(max_size=20),
)
def test_the_members_are_the_names_listed(status: int, content: bytes | None) -> None:
    """Every name, or a refusal that ends with the roster's own status."""
    held = {0: True, 1: False}.get(status)
    with (
        tempfile.TemporaryDirectory() as scratch,
        answering(lambda call: git_lists.holds(call, tracked=held)),
    ):
        path = Path(scratch) / POLICY
        path.parent.mkdir()
        if content is not None:
            path.write_bytes(content)
        if status == 128:
            with pytest.raises(tracked.GitUnanswerableError):
                roster.members(Path(scratch))
            return
        named = outcome(lambda: roster.members(Path(scratch)))
    expected = None if status else listed(content)
    found = named.status if isinstance(named, findings.RefusedError) else named
    assert found == (roster.REFUSED if expected is None else expected)


@given(st.sets(NAME, min_size=1, max_size=4), st.data())
def test_a_listing_reconciles_by_name(names: set[str], data: st.DataObject) -> None:
    """Green where the sets are equal; one finding for each name on one side."""
    listing = data.draw(
        st.lists(st.sampled_from(sorted(names)) | NAME | st.just(""), max_size=6)
        | st.permutations(sorted(names))
    )
    members: list[object] = [{"repo": name} for name in sorted(names)]
    document = data.draw(prop_gh.single(st.just(policy(members))))
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / POLICY).parent.mkdir()
        (root / POLICY).write_bytes(document)
        with answering(lambda call: git_lists.holds(call, tracked=True)):
            before = findings.written()
            status, _, _ = ended("t", lambda: roster.reconcile(listing, root))
            written = findings.written() - before
    seen = {name for name in listing if name.strip()}
    assert written == len(seen ^ names)
    assert status == (roster.EQUAL if seen == names else roster.DIFFERENT)
