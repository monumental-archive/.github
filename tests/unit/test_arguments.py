"""Table tests for belt/arguments.py, the argparse type the belt shares.

`count` reads a positive whole number, and any other text is argparse's
usage error naming it.
"""

import argparse

import pytest

from belt import arguments


@pytest.mark.parametrize(("text", "number"), [("1", 1), ("12", 12), ("007", 7)])
def test_a_positive_whole_number_is_read(text: str, number: int) -> None:
    """The digits, as their number."""
    assert arguments.count(text) == number


@pytest.mark.parametrize("text", ["", "0", "-1", "+1", " 1", "1.0", "1_0", "x"])
def test_any_other_text_is_refused(text: str) -> None:
    """No digits, a zero or anything beside digits is named."""
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        arguments.count(text)
    assert str(refused.value) == f"{text!r} is not a positive whole number"
