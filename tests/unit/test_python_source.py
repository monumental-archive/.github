"""Tests for python_source.py, Python's account of a text in git's lines (#3834)."""

import pytest

from belt import python_source
from belt.python_source import Comment


@pytest.mark.parametrize(
    ("text", "found"),
    [
        pytest.param(
            'a = 1\r# mypy: ignore-errors\nx: int = "s"\n',
            [Comment(1, 6, "# mypy: ignore-errors")],
            id="an inline config",
        ),
        pytest.param(
            '# c\r# type: ignore\nx: int = "s"\n',
            [Comment(1, 0, "# c"), Comment(1, 4, "# type: ignore")],
            id="a type ignore",
        ),
        pytest.param(
            "a = 1\r# pragma: no cover\nb = 2\n",
            [Comment(1, 6, "# pragma: no cover")],
            id="a coverage pragma",
        ),
        pytest.param(
            "x = 1\r# pragma: no mutate start\ny = 2\nz = 3\n# pragma: no mutate end\n",
            [
                Comment(1, 6, "# pragma: no mutate start"),
                Comment(4, 44, "# pragma: no mutate end"),
            ],
            id="a mutation region",
        ),
    ],
)
def test_a_comment_after_a_lone_carriage_return_is_given(
    text: str, found: list[Comment]
) -> None:
    """On git's line, at its offset."""
    assert python_source.comments(text) == found


@pytest.mark.parametrize(
    ("text", "found"),
    [
        pytest.param("s = '''\r# a\r\r# b'''\n", [], id="none in a string"),
        pytest.param(
            "s = '''\r# a\r'''  # b\n", [Comment(1, 17, "# b")], id="after a string"
        ),
        pytest.param("x = (\r1,\r)  # a\n", [Comment(1, 12, "# a")], id="a bracket"),
        pytest.param("x = 1 \\\r+ 2  # a\n", [Comment(1, 13, "# a")], id="a backslash"),
        pytest.param(
            "x = 1  # a\r\r\n# b\r\n# c",
            [Comment(1, 7, "# a"), Comment(2, 13, "# b"), Comment(3, 18, "# c")],
            id="before a CRLF",
        ),
        pytest.param(
            "s = '\u00e9\U0001f600'  # a\n", [Comment(1, 10, "# a")], id="wide"
        ),
        # The tokenizer failed on this, given the carriage return in a line.
        pytest.param("\r\x80", [], id="a control character"),
        pytest.param("", [], id="nothing"),
    ],
)
def test_a_comment_is_read_as_python_reads_it(text: str, found: list[Comment]) -> None:
    """Whatever stands before it, and none that a string holds."""
    assert python_source.comments(text) == found


@pytest.mark.parametrize(
    ("text", "parsed", "line"),
    [
        pytest.param("import typing\nA = 1\rB = 2\nX = 3\n", 4, 3, id="alone"),
        pytest.param("import typing\nA = 1\r\r\nX = 3\n", 4, 3, id="before a CRLF"),
        pytest.param("A = 1\rB = 2\n", 2, 1, id="on the line itself"),
        pytest.param("A = 1\nB = 2\n", 2, 2, id="none"),
    ],
)
def test_a_line_of_pythons_is_gits(text: str, parsed: int, line: int) -> None:
    """A lone carriage return ends one of Python's lines and none of git's (#3698)."""
    assert python_source.git_line(text, parsed) == line
