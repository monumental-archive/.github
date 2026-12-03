"""crates_index.py's index paths, on crate names nobody wrote down.

The properties of `test_crates_index.py`'s fixed rows (#1548), over
generated crate names:

- Invariance (V): a name's record is the lowercased name, under
  cargo's bucket for its length, whatever its case: two spellings
  that differ only in case share a record, and two names that differ
  otherwise never do.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example
from hypothesis import strategies as st

from belt import crates_index as ci
from belt.testing.typed_hypothesis import given

# crates.io names: ASCII letters, digits, `-` and `_`, letter first.
NAME = st.from_regex(r"[A-Za-z][A-Za-z0-9_-]{0,63}", fullmatch=True)


def bucket(lower: str) -> str:
    """Cargo's directory for a lowercased name, from its documentation.

    Returns:
        The directory part of the record's path.

    """
    match len(lower):
        case 1 | 2:
            return str(len(lower))
        case 3:
            return f"3/{lower[0]}"
        case _:
            return f"{lower[0:2]}/{lower[2:4]}"


# The record follows the crate, not the spelling.
@given(NAME)
@example("A")
@example("abc")
@example("Serde")
def test_record_is_the_lowercased_name_in_its_bucket(name: str) -> None:
    """Bucket by length, then the lowercased name."""
    lower = name.lower()
    assert ci.index_path(name) == f"{bucket(lower)}/{lower}"
    assert ci.index_path(name.swapcase()) == ci.index_path(name)
    assert ci.index_url(name) == f"{ci.INDEX}/{ci.index_path(name)}"


@given(NAME, NAME)
def test_distinct_crates_distinct_records(one: str, two: str) -> None:
    """Names that differ beyond case never share a record."""
    if one.lower() == two.lower():
        return
    assert ci.index_path(one) != ci.index_path(two)
