"""The one generator of documents of a wrong shape (#3652).

A property that hands the belt a tool's document, `misshapen(DOCUMENTS)`,
draws one of them with any JSON value in the place of one of its own, at
any depth: the shapes the tool does not print, each one step from one it
does, so that every field a reader reads is met wrong.

What it promises, held here: what is drawn is a JSON object still, and
differs from a drawn document in one value alone.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import copy
import functools
import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def places(value: object) -> Iterator[Callable[[object], None]]:
    """Walk a document to every value in it, the document itself aside.

    Yields:
        For each, what puts another in its place.

    """
    if decoded.is_object(value):
        for key, held in value.items():
            yield functools.partial(value.__setitem__, key)
            yield from places(held)
    if decoded.is_array(value):
        for index, held in enumerate(value):
            yield functools.partial(value.__setitem__, index)
            yield from places(held)


@st.composite
def misshapen(
    draw: st.DrawFn, documents: st.SearchStrategy[dict[str, object]]
) -> dict[str, object]:
    """Draw a document, any JSON value in the place of one of its own.

    `documents` draws none that is empty, which has no value to replace.

    Returns:
        The document.

    """
    drawn = copy.deepcopy(draw(documents))
    draw(st.sampled_from(list(places(drawn))))(draw(JSON))
    return drawn


def changes(before: object, after: object) -> int:
    """Count the places where two documents differ, a whole value as one.

    Returns:
        How many.

    """
    if decoded.is_object(before) and decoded.is_object(after) and [*before] == [*after]:
        return sum(changes(before[key], after[key]) for key in before)
    if decoded.is_array(before) and decoded.is_array(after):
        if len(before) == len(after):
            return sum(map(changes, before, after))
        return 1
    return int(before != after)


SHAPE = {"packages": [{"name": "a", "kinds": ["lib", "bin"]}, {}], "root": None}


@given(misshapen(st.just(SHAPE)))
def test_one_value_of_a_document_is_another(drawn: dict[str, object]) -> None:
    """Still a document; and the one it was drawn from is not changed."""
    read: object = json.loads(json.dumps(drawn))
    assert read == drawn
    assert [*drawn] == [*SHAPE]
    # One, or none where the value drawn is the one that was there.
    assert changes(SHAPE, drawn) <= 1
