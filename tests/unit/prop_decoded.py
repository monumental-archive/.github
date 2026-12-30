"""decoded.py's loaders, over inputs nobody wrote down (#1676).

The properties of `test_decoded.py`'s rows:

- Totality (T): `load_json` and `load_toml` of any bytes return a
  value or raise `UndecodableError`, and nothing else, and `shown_text`
  of any bytes is text.
- Round trip (R): `load_json(json.dumps(v).encode())` is `v` for any
  finite JSON value with unique keys, which is everything the canon
  writes.
- Depth (D): nesting up to MAX_DEPTH decodes and deeper is refused by
  the bound, whatever the interpreter's stack, arrays and objects alike.
- Markdown (M): a text `markdown_text` gives holds no NUL, and every
  character that is not one is as it was (#3721).
- Lines (L): `lines` gives as many as the text has newlines, and one
  more where text follows the last; none holds one. `ended_lines` gives
  as many, which joined are the text. Bytes read as their text does.
- Refusal (N): a document with a lone surrogate in any string or key, a
  number no float holds and a string no path holds are each the named
  refusal, and every other one is its value (#3685).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded
from tests.support.prop_json import JSON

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
@given(JSON)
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


# T: a failed tool's words are shown, whatever bytes they are.
@given(st.binary() | st.text().map(str.encode))
@example(b"a\xff\r\n")
def test_any_words_are_shown(source: bytes) -> None:
    """Text that can be written, and `load_text`'s own where it reads them."""
    said = decoded.shown_text(source)
    assert said.encode().decode() == said
    try:
        read = decoded.load_text(source)
    except decoded.UndecodableError:
        assert "\\x" in said
        return
    assert said == read


# M: a text given to GitHub to show holds no NUL.
@given(st.text() | st.text("\0a"))
def test_a_text_to_show_holds_no_nul(text: str) -> None:
    """Each is U+FFFD, and every other character is where it was."""
    shown = decoded.markdown_text(text)
    assert "\0" not in shown
    was = zip(text, shown, strict=True)
    assert all(now == ("\ufffd" if old == "\0" else old) for old, now in was)


# N: what a caller could not print, open or count is refused where it is read.
def half(before: str, surrogate: str, after: str) -> str:
    """Spell a text with half a pair in it, which no neighbour completes.

    Returns:
        The text.

    """
    return f"{before}{surrogate}{after}"


BROKEN = st.builds(half, st.text(), st.characters(categories=["Cs"]), st.text())
ANY_TEXT = st.text() | BROKEN


def loose(children: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Wrap values as `nested` does, a key any text JSON can spell.

    Returns:
        The strategy one level deeper.

    """
    arrays: st.SearchStrategy[object] = st.lists(children, max_size=4)
    objects: st.SearchStrategy[object] = st.dictionaries(ANY_TEXT, children, max_size=4)
    return st.one_of(arrays, objects)


def texts(value: object) -> list[str]:
    """List every string and key a value holds.

    Returns:
        The texts.

    """
    if isinstance(value, str):
        return [value]
    if decoded.is_array(value):
        return [text for item in value for text in texts(item)]
    if decoded.is_object(value):
        return [*value, *texts([*value.values()])]
    return []


def is_half(char: str) -> bool:
    """Say whether a character is half of a surrogate pair.

    Returns:
        True for U+D800 to U+DFFF.

    """
    return 0xD800 <= ord(char) <= 0xDFFF


@given(st.recursive(ANY_TEXT | st.integers(), loose, max_leaves=10))
def test_a_surrogate_anywhere_is_refused(value: object) -> None:
    """The value where every text is one, else the refusal, naming where."""
    source = json.dumps(value).encode()
    if not any(is_half(char) for text in texts(value) for char in text):
        assert decoded.load_json(source) == value
        return
    with pytest.raises(
        decoded.UndecodableError, match=r"^\$.* holds a lone surrogate$"
    ):
        decoded.load_json(source)


# The first integer that rounds past the largest float.
PAST = 2**1024 - 2**970


@given(st.integers() | st.integers(-(10**400), 10**400))
@example(PAST - 1)
@example(PAST)
@example(-PAST)
def test_an_integer_is_a_float_or_refused(value: int) -> None:
    """Its float up to the range's end, the refusal past it."""
    if abs(value) < PAST:
        got = decoded.as_number(value, "n")
        assert got == pytest.approx(float(value), rel=0, abs=0)
        return
    with pytest.raises(decoded.UndecodableError, match=r"^n does not fit"):
        decoded.as_number(value, "n")


@given(ANY_TEXT)
@example("a\0b")
@example("a\udc80b")
def test_a_string_is_a_path_or_refused(name: str) -> None:
    """A path the system can be asked about, or the refusal."""
    lone = [ord(char) for char in name if is_half(char)]
    # Python spells a file name's byte that is not UTF-8 as U+DC80 to U+DCFF.
    if "\0" in name or any(not 0xDC80 <= code <= 0xDCFF for code in lone):
        with pytest.raises(decoded.UndecodableError, match=r"^p is not a path$"):
            decoded.as_path(name, "p")
        return
    path = decoded.as_path(name, "p")
    assert path == Path(name)
    assert path.resolve().is_absolute()
