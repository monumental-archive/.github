"""The generator of TOML documents, and their writer (#3682).

A property whose code reads TOML draws from here:

- `VALUE` is any value TOML can write, so none is null: JSON's generator
  cannot stand in for it.
- `document("tools", "env")` is a table of any keys, those named likely
  among them. A property that needs a key of a given shape puts it in the
  table it draws.
- `written` writes a table as a document, and `inline` one value of it.

What the generator promises is its own property: the belt's reader gives
back what was written.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import datetime as dt
import json
import math

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded


def string(text: str) -> str:
    """Write a TOML basic string.

    Returns:
        The quoted string: JSON's escapes, which TOML shares, plus DEL,
        which TOML forbids raw and JSON leaves alone.

    """
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def number(value: float) -> str:
    """Write a TOML float, the non-finite spellings included.

    Returns:
        The TOML text.

    """
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return repr(value)


def inline(value: object) -> str:
    """Write a value as TOML has it on one line.

    Returns:
        The TOML text.

    """
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = number(value)
    elif isinstance(value, str):
        text = string(value)
    elif isinstance(value, dt.date | dt.time):
        text = value.isoformat()
    elif decoded.is_array(value):
        text = "[" + ", ".join(map(inline, value)) + "]"
    elif decoded.is_object(value):
        pairs = (f"{string(k)} = {inline(v)}" for k, v in value.items())
        text = "{" + ", ".join(pairs) + "}"
    else:
        text = str(value)
    return text


def written(table: dict[str, object]) -> str:
    """Write a document, one line for each of its top-level keys.

    Returns:
        The TOML text.

    """
    return "".join(f"{string(k)} = {inline(v)}\n" for k, v in table.items())


def nested(inner: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Wrap values in an array or a table.

    Returns:
        The strategy one level deeper.

    """
    arrays: st.SearchStrategy[object] = st.lists(inner, max_size=3)
    tables: st.SearchStrategy[object] = st.dictionaries(
        st.text(max_size=6), inner, max_size=3
    )
    return arrays | tables


def as_written[T: (dt.datetime, dt.time)](moment: T) -> T:
    """Drop a moment's `fold`, which Python has and TOML does not.

    Returns:
        The moment TOML can say.

    """
    return moment.replace(fold=0)


# A date-time's offset, which TOML writes in whole minutes, or none.
OFFSET = st.none() | st.integers(-1439, 1439).map(
    lambda minutes: dt.timezone(dt.timedelta(minutes=minutes))
)
SCALAR: st.SearchStrategy[object] = st.one_of(
    st.text(max_size=8),
    st.integers(),
    st.booleans(),
    st.floats(width=64),
    st.datetimes(timezones=OFFSET).map(as_written),
    st.dates(),
    st.times().map(as_written),
)
# Any value TOML has.
VALUE: st.SearchStrategy[object] = st.recursive(SCALAR, nested, max_leaves=10)


def document(*held: str, size: int = 2) -> st.SearchStrategy[dict[str, object]]:
    """Draw a table of any keys, each name in `held` a likely one.

    Returns:
        The strategy.

    """
    anything = st.dictionaries(st.text(max_size=6), VALUE, max_size=size)
    wanted: dict[str, st.SearchStrategy[object]] = dict.fromkeys(held, VALUE)
    named: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
        {}, optional=wanted
    )
    return st.builds(dict[str, object].__or__, anything, named)


@given(document("tools", "include"))
def test_a_document_reads_back_as_the_table_written(table: dict[str, object]) -> None:
    """Every key and value, in order; `repr` tells `nan`, `-0.0` and `True`."""
    assert repr(decoded.load_toml(written(table).encode())) == repr(table)
