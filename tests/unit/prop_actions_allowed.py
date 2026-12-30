"""actions_allowed.py's audit, on settings nobody wrote down (#3667).

The properties of `test_actions_allowed.py`'s fixed rows. What comes from
outside is what `gh` gives for the org's setting, and what git says of the
tree. The belt's own list is its config's, read once.

- Whatever `gh` gives, the setting is read as it was answered, or refused:
  a call that failed is never an input to the comparison.
- The command is green on the canon exactly where the live patterns are
  the belt's, in any order, and both switches stand as the belt has them;
  each of the three that differs is named, and no other.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import actions_allowed as aa
from belt import decoded, findings, identity
from tests.support import git_lists, prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

OWNER = "monumental-archive"
ENDPOINT = f"orgs/{OWNER}/actions/permissions/selected-actions"


def setting(
    patterns: st.SearchStrategy[object],
) -> st.SearchStrategy[dict[str, object]]:
    """Draw the setting's document, each of its keys there or not.

    Returns:
        The strategy.

    """
    switch: st.SearchStrategy[object] = st.booleans() | JSON
    return st.fixed_dictionaries(
        {"patterns_allowed": patterns},
        optional={"github_owned_allowed": switch, "verified_allowed": switch},
    )


DOCUMENT: st.SearchStrategy[object] = st.one_of(
    setting(st.lists(st.text(max_size=5), max_size=3)), setting(JSON), JSON
)


def expected(out: bytes) -> aa.Live | str:
    """Read an answer that came, as the audit is to read it.

    Returns:
        The setting, or the words of its refusal.

    """
    document = outcome(lambda: decoded.load_json(out))
    if isinstance(document, decoded.UndecodableError):
        return f"the answer from {ENDPOINT} could not be read: {document}"
    held = document if decoded.is_object(document) else {}
    allowed = held.get("patterns_allowed")
    if not decoded.is_strings(allowed):
        return (
            "the endpoint answered without patterns_allowed"
            " — refusing to compare against null"
        )
    return aa.Live(
        allowed, held.get("github_owned_allowed"), held.get("verified_allowed")
    )


@given(prop_gh.answers(prop_gh.single(DOCUMENT)))
def test_the_setting_is_read_as_answered(answer: Answer) -> None:
    """The three keys as they stand, or the refusal that says why not."""
    with answering(lambda _call: answer) as tools:
        read = outcome(lambda: aa.live_setting(OWNER))
    assert [call.argv[1:] for call in tools.calls] == [["api", ENDPOINT]]
    failed = f"could not read {ENDPOINT}"
    found = str(read) if isinstance(read, findings.RefusedError) else read
    assert found == (failed if answer.status else expected(answer.out))


@pytest.fixture(scope="module")
def own() -> list[str]:
    """Read what the live setting should list: the belt's, GitHub's owners aside.

    Returns:
        The patterns.

    """
    return [p for p in aa.patterns() if p not in aa.GITHUB_OWNED]


def changed(patterns: list[str], how: str) -> list[str]:
    """Change a listing as a click in the settings page would, or not.

    Returns:
        The patterns.

    """
    match how:
        case "one more":
            return [*patterns, "evil/*"]
        case "one fewer":
            return patterns[1:]
        case "one twice":
            return [*patterns, patterns[0]]
        case "two as one":
            first, second, *rest = sorted(patterns)
            return [f"{first} {second}", *rest]
        case _:
            return patterns


SWITCH: st.SearchStrategy[object] = st.sampled_from([True, False, None, 1, 0, "true"])


HOW = st.sampled_from([
    *["as it is"] * 4,
    "one more",
    "one fewer",
    "one twice",
    "two as one",
])


@given(
    st.sampled_from([0, 0, 0, 1, 128]),
    HOW,
    st.tuples(SWITCH, SWITCH) | st.just((True, False)),
    st.data(),
)
def test_the_command_names_each_difference(
    own: list[str],
    tracked: int,
    how: str,
    switches: tuple[object, object],
    data: st.DataObject,
) -> None:
    """Green where nothing differs; red naming what does, and nothing else."""
    owned, verified = switches
    document: dict[str, object] = {
        "patterns_allowed": data.draw(st.permutations(changed(own, how))),
        "github_owned_allowed": owned,
        "verified_allowed": verified,
    }
    printed = data.draw(prop_gh.single(st.just(document)))

    def answer(call: Call) -> Answer:
        if call.program == "git":
            assert call.argv[-1] == identity.DECLARATION
            return git_lists.holds(call, tracked={0: True, 1: False}.get(tracked))
        return Answer(0, printed)

    with pytest.MonkeyPatch.context() as patched, answering(answer) as tools:
        patched.setattr(aa, "patterns", lambda: [*aa.GITHUB_OWNED, *own])
        status, _, err = ended("t", lambda: aa.main([]))
    if tracked:
        assert status == (0 if tracked == 1 else 1)
        assert [call.program for call in tools.calls] == ["git"]
        return
    named = {
        "patterns differ": how != "as it is",
        "github_owned_allowed is false": owned is not True,
        "verified_allowed is true": verified is not False,
    }
    assert {words for words in named if words in err} == {
        words for words, differs in named.items() if differs
    }
    assert status == (1 if any(named.values()) else 0)
