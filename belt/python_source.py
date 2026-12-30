"""What Python's account of a source text is in the belt's terms (#3834).

Python ends a line at a newline, a CRLF or a lone carriage return, and
git at a newline alone (belt/decoded.py, #3566), so a git line can hold
several of Python's. What stands in a file is Python's to say, since the
tools the belt speaks for (mypy, coverage.py, mutmut) read it by
Python's rule; the line the belt prints is git's.

- `comments` reads a text's comments, each with git's line, where it
  starts in the text, and its words. A `#` inside a string is none.
- `git_line` turns a line `ast` gives into git's.
"""

import io
import tokenize
from typing import NamedTuple


class Comment(NamedTuple):
    """One comment: git's line, the offset of its `#` in the text, its words."""

    line: int
    offset: int
    words: str


def starts(text: str) -> list[tuple[int, int]]:
    """Find where each of Python's lines starts.

    Returns:
        For each, git's number for the line it is in, from 1, and its
        offset in the text.

    """
    found: list[tuple[int, int]] = []
    line, offset = 1, 0
    for held in io.StringIO(text, newline="").readlines():
        found.append((line, offset))
        line += held.endswith("\n")
        offset += len(held)
    return found


def git_line(text: str, parsed: int) -> int:
    """Give git's number for the line Python's parser puts a node on (#3698).

    Returns:
        The line, from 1.

    """
    return starts(text)[parsed - 1][0]


def comments(text: str) -> list[Comment]:
    """Read every comment of a Python source text.

    `tokenize` is handed the lines Python reads, each ended by a newline:
    given a carriage return inside a line, it reads the comment after it as
    code. What it raises of a text it cannot read is the caller's.

    Returns:
        The comments, in order.

    """
    at = starts(text)
    found: list[Comment] = []
    for token in tokenize.generate_tokens(io.StringIO(text, newline=None).readline):
        if token.type == tokenize.COMMENT:
            row, column = token.start
            line, offset = at[row - 1]
            found.append(Comment(line, offset + column, token.string))
    return found
