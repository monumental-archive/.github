"""version_order.py's order, on any version and any text.

- M: a run of digits orders as `int` orders it, for a run `int` reads.
- M: a release tag orders by its numbers, then by whether it is a
  pre-release (`sort -V` puts the bare version first), then by the
  pre-release's word and its number, modelled apart as a tuple.
- V: any two texts are ordered, by one order whichever comes first, and
  they tie only where they differ in a number's leading zeros. A digit
  run longer than `int` reads is ordered too.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
import sys

from hypothesis import example, given
from hypothesis import strategies as st

from belt import version_order

type Release = tuple[tuple[int, int, int], tuple[str, int] | None]

NUMBER = st.integers(min_value=0, max_value=200)
RELEASE: st.SearchStrategy[Release] = st.tuples(
    st.tuples(NUMBER, NUMBER, NUMBER),
    st.none() | st.tuples(st.sampled_from(["alpha", "beta", "rc"]), NUMBER),
)
LONG = "1" * (sys.get_int_max_str_digits() + 1)


DIGITS = st.from_regex(r"[0-9]{1,30}", fullmatch=True)


@given(DIGITS, DIGITS)
@example("9", "10")
@example("0", "00")
def test_a_run_of_digits_orders_as_its_integer(one: str, other: str) -> None:
    """Before, after and level with another exactly as the two integers are."""
    first, second = version_order.number(one), version_order.number(other)
    assert (first < second) == (int(one) < int(other))
    assert (first == second) == (int(one) == int(other))


def tag(release: Release) -> str:
    """Write a release's tag.

    Returns:
        `vX.Y.Z`, with `-word.N` for a pre-release.

    """
    numbers, pre = release
    ending = "" if pre is None else f"-{pre[0]}.{pre[1]}"
    return f"v{'.'.join(map(str, numbers))}{ending}"


def place(release: Release) -> tuple[tuple[int, int, int], tuple[str, int]]:
    """Model a release's place, apart from the code.

    Returns:
        What two releases are compared by.

    """
    numbers, pre = release
    return numbers, pre or ("", 0)


@given(st.lists(RELEASE, max_size=8))
def test_releases_order_by_their_numbers(releases: list[Release]) -> None:
    """The tags sorted by the key are the releases sorted by the model."""
    ordered = sorted(map(tag, releases), key=version_order.key)
    assert ordered == [tag(release) for release in sorted(releases, key=place)]


# Digits and dots often, so two texts meet at a number; and a digit that is
# not ASCII, which is text to `sort -V`.
TEXT = st.text(st.one_of(st.sampled_from("0019.\u0663"), st.characters()), max_size=12)


def unpadded(text: str) -> str:
    """Write a text with no number led by a zero it does not need.

    Returns:
        The text, each digit run without its leading zeros.

    """
    return re.sub(r"[0-9]+", lambda run: run[0].lstrip("0") or "0", text)


@given(TEXT, TEXT)
@example("v1", "v01")
@example(f"v{LONG}", f"v{LONG}0")
@example("v\u0663", "v3")
def test_any_two_texts_are_ordered(one: str, other: str) -> None:
    """One is first, whichever is asked first; a tie is a leading zero's."""
    first, second = version_order.key(one), version_order.key(other)
    assert (first < second) == (second > first)
    assert (first == second) == (unpadded(one) == unpadded(other))
    assert (first == second) == (not first < second and not second < first)
