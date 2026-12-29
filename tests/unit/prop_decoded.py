"""decoded.py's loaders, over inputs nobody wrote down (#1676).

The properties of `test_decoded.py`'s rows:

- Totality (T): `load_json` and `load_toml` of any bytes return a
  value or raise `UndecodableError`, and nothing else.
- Round trip (R): `load_json(json.dumps(v).encode())` is `v` for any
  finite JSON value with unique keys, which is everything the canon
  writes.
- Depth (D): nesting up to MAX_DEPTH decodes and deeper is refused by
  the bound, whatever the interpreter's stack, arrays and objects alike.
- Lines (L): `lines` gives as many as the text has newlines, and one
  more where text follows the last; none holds one. `ended_lines` gives
  as many, which joined are the text. Bytes read as their text does.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from collections.abc import Callable

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded

# A JSON scalar the canon could write: no NaN, no infinity.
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


VALUE: st.SearchStrategy[object] = st.recursive(SCALAR, nested, max_leaves=20)
# One value of every kind, nested.
SAMPLE: dict[str, object] = {"a": [1, 2.5, None, "x"], "b": {"": True}}

# The loaders, each judged the same way.
Loader = Callable[[bytes], object]
LOADERS: tuple[Loader, ...] = (decoded.load_json, decoded.load_toml)


def answers(load: Loader, source: bytes) -> bool:
    """Load source; a value or the one refusal is an answer.

    Returns:
        True once the loader returned or refused; anything else raises.

    """
    try:
        load(source)
    except decoded.UndecodableError:
        return True
    return True


# Any text, the characters another tool ends a line at among it.
TEXT = st.one_of(st.text(), st.text(alphabet="ab\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"))


# T: a value or UndecodableError, and nothing else, from any input.
@given(st.binary())
@example(b"\xff")
@example(b'{"a": 1, "a": 2}')
@example(b"[NaN]")
@example(b"[1e999]")
@example(b"[" * 100_000)
@example(b"a = " + b"[" * 10_000 + b"]" * 10_000)
@example(b"1" * 5_000)
def test_any_bytes(source: bytes) -> None:
    """Both loaders answer any bytes."""
    for load in LOADERS:
        assert answers(load, source)


# R: what json.dumps writes, load_json reads back unchanged.
@given(VALUE)
@example(SAMPLE)
def test_dumps_then_load(value: object) -> None:
    """Every finite value with unique keys survives the trip."""
    assert value == decoded.load_json(json.dumps(value).encode())


# D: the bound, not the stack, decides how deep a document may go.
@given(st.integers(1, 2 * decoded.MAX_DEPTH), st.sampled_from(["[", "{"]))
@example(decoded.MAX_DEPTH, "[")
@example(decoded.MAX_DEPTH + 1, "{")
def test_either_side_of_the_bound(depth: int, opener: str) -> None:
    """At or under the bound, a value; past it, the bound's refusal."""
    if opener == "[":
        source = b"[" * depth + b"]" * depth
    else:
        source = b'{"k":' * depth + b"0" + b"}" * depth
    if depth <= decoded.MAX_DEPTH:
        assert decoded.load_json(source) is not None
        return
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.load_json(source)
    assert f"nested deeper than {decoded.MAX_DEPTH} levels" == str(caught.value)


# L: a line ends at a newline and at nothing else.
@given(TEXT)
@example("")
@example("a\r\nb\rc\n")
def test_a_line_is_a_newline_s(text: str) -> None:
    """The count of newlines, one more where the text does not end in one."""
    found = decoded.lines(text)
    ended = decoded.ended_lines(text)
    after = text.rpartition("\n")[2]
    assert len(found) == len(ended) == text.count("\n") + bool(after)
    assert not any("\n" in line for line in found)
    assert "".join(ended) == text
    assert decoded.lines(text.encode()) == [line.encode() for line in found]
    assert decoded.ended_lines(text.encode()) == [line.encode() for line in ended]
