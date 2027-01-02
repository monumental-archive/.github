"""Rows for own_words.py: where the belt's words go in a command (#4037)."""

import pytest

from belt import own_words


@pytest.mark.parametrize(
    ("line", "taken", "want"),
    [
        pytest.param("", (), "+ =", id="no word"),
        pytest.param("-k x tests", (), "-k x tests + =", id="no terminator"),
        pytest.param("-k x -- tests", (), "-k x + = -- tests", id="a terminator"),
        pytest.param("-- a -- b", (), "+ = -- a -- b", id="the first of two"),
        pytest.param("-j -- a", {0, 1}, "-j -- a + =", id="a value alone"),
        pytest.param("-j -- a -- b", {0, 1}, "-j -- a + = -- b", id="a value first"),
    ],
)
def test_the_words_go_where_the_options_end(
    line: str, taken: set[int], want: str
) -> None:
    """Before the first `--` that is no option's value, or last."""
    assert own_words.with_words(line.split(), ["+", "="], taken) == want.split()
