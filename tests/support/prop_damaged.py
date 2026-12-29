"""The one generator of a document that is wrong in one place (#3692).

A property that draws any document seldom gets past a reader's first
refusal. `broken` takes a document the reader accepts, and draws it with one
value, at any depth, swapped for any other JSON value, or one key dropped:

    @given(broken(DOCUMENT))                # one document
    @given(documents.flatmap(broken))       # a strategy of them

What it promises, held here: the document drawn differs from the one given
in exactly one place, as `differences` counts them. The values it swaps in
are `prop_json.py`'s.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded
from tests.support.prop_json import JSON


def differences(before: object, after: object) -> int:
    """Count the places where a document differs from the one given.

    A key dropped is one place, and so is a value swapped whole. Two objects
    are read key by key where the second lacks at most one key of the first
    and has no other, and two arrays item by item where they are as long.

    Returns:
        The number; 0 for the same document, `1`, `1.0` and `true` told
        apart.

    """
    if decoded.is_object(before) and decoded.is_object(after):
        dropped = len(before) - len(after)
        if after.keys() <= before.keys() and dropped <= 1:
            return dropped + sum(differences(before[k], after[k]) for k in after)
    if (
        decoded.is_array(before)
        and decoded.is_array(after)
        and len(before) == len(after)
    ):
        return sum(map(differences, before, after, strict=True))
    return int(json.dumps(before) != json.dumps(after))


@st.composite
def broken(draw: st.DrawFn, document: object) -> object:
    """Swap one value of a document for any other, or drop one key.

    Returns:
        The document, the rest of it as it was.

    """
    if decoded.is_object(document) and document and draw(st.booleans()):
        key = draw(st.sampled_from([*document]))
        if draw(st.booleans()):
            return {name: value for name, value in document.items() if name != key}
        return {**document, key: draw(broken(document[key]))}
    if decoded.is_array(document) and document and draw(st.booleans()):
        index = draw(st.integers(0, len(document) - 1))
        changed = draw(broken(document[index]))
        return [*document[:index], changed, *document[index + 1 :]]
    return draw(JSON.filter(lambda value: differences(document, value) == 1))


@given(JSON.flatmap(lambda before: st.tuples(st.just(before), broken(before))))
def test_a_broken_document_differs_in_one_place(drawn: tuple[object, object]) -> None:
    """Whatever the document, and however deep the place."""
    before, after = drawn
    assert differences(before, after) == 1


@given(JSON, JSON, st.text())
def test_the_places_are_counted(one: object, other: object, key: str) -> None:
    """None in the same document, one for a key, two in two items that differ."""
    assert differences(one, one) == 0
    assert differences({key: one}, {}) == 1
    assert differences([one, [one]], [one, [one, one]]) == 1
    assert differences([0, "a"], [1, "b"]) == 2
    apart = json.dumps(one, sort_keys=True) != json.dumps(other, sort_keys=True)
    assert (differences(one, other) > 0) is apart
