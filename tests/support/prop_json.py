"""The one generator of JSON documents the property files draw from (#3677).

`JSON` draws any value the belt reads from a JSON document. It draws no
string UTF-8 cannot carry, a lone surrogate, since such a string is
refused where the document is read (#3685). A property that hands the
belt a document another party wrote draws from it, alone or in a field
of a document of its own shape.

`nested` puts values in an array or an object, for a document with other
scalars: a TOML one, which has no null.

What `JSON` promises, held here: every value it draws is a JSON document,
so no NaN and no infinity, and writing it and reading it back changes
nothing.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded

SCALAR: st.SearchStrategy[object] = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(),
)


def nested(children: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Wrap values in an array or an object with unique string keys.

    Returns:
        The strategy one level deeper.

    """
    arrays: st.SearchStrategy[object] = st.lists(children, max_size=4)
    objects: st.SearchStrategy[object] = st.dictionaries(
        st.text(), children, max_size=4
    )
    return st.one_of(arrays, objects)


JSON: st.SearchStrategy[object] = st.recursive(SCALAR, nested, max_leaves=20)


@given(JSON)
def test_every_value_is_a_document(value: object) -> None:
    """Written as strict JSON and read back, it is the same value."""
    written = json.dumps(value, allow_nan=False)
    assert decoded.load_json(written.encode()) == value
