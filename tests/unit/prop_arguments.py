"""arguments.py's `count`, on any text a command line can carry.

The property, through the argparse parser that calls it as each command's
does:

- R: a text is read as its number where it is a positive whole number,
  and every other ends in argparse's own usage error, exit 2, naming the
  argument. Nothing else is raised, by a number of any length either.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import argparse
import io
import sys
from contextlib import redirect_stderr

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import arguments

USAGE = 2


class Args(argparse.Namespace):
    """The one argument, typed as parsed."""

    of: int


def parsed(text: str) -> int:
    """Parse one word as a command that takes a count does.

    Returns:
        The number.

    """
    parser = argparse.ArgumentParser(prog="belt x")
    parser.add_argument("of", type=arguments.count, metavar="OF")
    return parser.parse_args(["--", text], namespace=Args()).of


@given(st.integers(min_value=1), st.integers(min_value=0, max_value=5))
def test_a_positive_whole_number_is_read(number: int, zeros: int) -> None:
    """Its digits, whatever zeros lead them."""
    assert parsed("0" * zeros + str(number)) == number


@given(
    st.one_of(
        st.text(),
        st.integers(max_value=0).map(str),
        st.floats().map(str),
        st.integers(min_value=1).map(lambda number: f" {number}"),
        st.integers(min_value=1).map(lambda number: f"+{number}"),
    )
)
@example("9" * (sys.get_int_max_str_digits() + 1))
def test_any_other_text_is_a_usage_error(text: str) -> None:
    """A number for decimal digits alone, else exit 2 naming the argument."""
    said = io.StringIO()
    if text.isdecimal() and len(text) <= sys.get_int_max_str_digits() and int(text):
        assert parsed(text) == int(text)
        return
    with redirect_stderr(said), pytest.raises(SystemExit) as ended:
        parsed(text)
    assert ended.value.code == USAGE
    assert "belt x: error: argument OF: " in said.getvalue()
