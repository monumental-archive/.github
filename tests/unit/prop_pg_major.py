"""pg_major.py's reader, on digits nobody wrote down (#3666).

- V: a number is read exactly when Postgres can give it as a major, up to
  the largest its version number holds; any other is refused by name.
- R: any text is a number or the one refusal, never a ValueError, whatever
  digits it is written in and however many.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from decimal import Decimal

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, pg_major
from tests.support.outcome import outcome


# A major's digits: every number a major can be, and no other.
@given(st.integers(0, 3 * pg_major.LARGEST), st.integers(0, 1))
@example(pg_major.LARGEST, 0)
@example(pg_major.LARGEST + 1, 0)
@example(10**4300, 0)
def test_a_major_is_a_number_postgres_can_give(number: int, zeros: int) -> None:
    """Up to the largest its version number holds; past it, refused by name."""
    text = "0" * zeros + Decimal(number).to_eng_string()
    read = outcome(lambda: pg_major.major(text, "it"))
    if isinstance(read, findings.RefusedError):
        assert str(read) == "'it' names no Postgres major"
        assert number > pg_major.LARGEST or len(text) > len(str(pg_major.LARGEST))
    else:
        assert read == number
        assert number <= pg_major.LARGEST


@given(st.text(max_size=8) | st.text(st.sampled_from("0189²½٣१"), max_size=8))
@example("²")
@example("٣")
def test_any_text_is_a_major_or_refused(text: str) -> None:
    """Only a run of ASCII digits is read, and `digits` says which those are."""
    read = outcome(lambda: pg_major.major(text, "it"))
    if isinstance(read, int):
        assert pg_major.digits(text)
        assert str(read) == (text.lstrip("0") or "0")
    else:
        assert isinstance(read, decoded.UndecodableError)
