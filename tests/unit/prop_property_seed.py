"""belt/property_seed.py, over values and bounds nobody wrote down (#3774).

The properties beside `test_property_seed.py`'s fixed rows:

- Refusal (R): a value is the number its ASCII digits write, where that is
  below the bound, or a usage error; it ends no other way.
- Invariance (V): with none given, the seed drawn is one the reader takes
  back as itself, so a printed seed always reruns its search.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, property_seed
from tests.support.outcome import outcome

BOUND = st.integers(1, 2**64) | st.integers(1, 20)
# What an environment variable can hold, and numbers about every bound.
VALUE = (
    st.text("0123456789-+_ \n٣²", min_size=1, max_size=6)
    | st.text(st.characters(exclude_characters="\0"), min_size=1)
    | st.builds(
        "{}{}".format, st.integers(0, 3).map("0".__mul__), st.integers(0, 2**65)
    )
)


@given(VALUE, BOUND)
@example("9" * 5000, 2**64)
@example("0" * 5000 + "7", 2**31)
@example(str(2**64), 2**64)
@example(str(2**64 - 1), 2**64)
@example("5\n", 10)
def test_a_value_is_its_own_number_below_the_bound_or_refused(
    value: str, bound: int
) -> None:
    """The number wherever it is ASCII digits below the bound, else status 2."""
    got = outcome(lambda: property_seed.read({property_seed.VARIABLE: value}, bound))
    written = re.fullmatch(r"0*([0-9]{1,20})", value)
    if written is not None and int(written[1]) < bound:
        assert got == int(written[1])
        return
    assert isinstance(got, findings.RefusedError)
    assert got.status == 2
    assert str(got) == (
        f"{property_seed.VARIABLE} must be an integer from 0 to {bound - 1},"
        f" got {value!r}"
    )


@given(st.sampled_from([{}, {property_seed.VARIABLE: ""}]), BOUND)
@example({}, 1)
def test_a_drawn_seed_is_one_the_reader_takes_back(
    environ: dict[str, str], bound: int
) -> None:
    """Below the bound, and the same number when the run is given it."""
    drawn = property_seed.read(environ, bound)
    assert 0 <= drawn < bound
    assert property_seed.read({property_seed.VARIABLE: str(drawn)}, bound) == drawn
