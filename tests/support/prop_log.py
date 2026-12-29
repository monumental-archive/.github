r"""The one generator of the lines a tool printed (.github#3567, item 4).

A tool's log is the tool's lines with whatever the program under it wrote
mixed in, so a line here is any text, and bytes that are not UTF-8 and a
terminal's escapes among it. A property writes the lines it draws with
`log`, and reads what the belt makes of one with `text`.

What `LINE` promises, held here: a newline is in none, so `log`'s lines
are read back as they were drawn by the belt's one rule, `decoded.lines`,
whatever else that some reader ends a line at is in them: a form feed,
U+0085, U+2028. A lone carriage return is left out: `subprocess` still
turns one into a newline where it decodes for the belt (.github#3679).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded

if TYPE_CHECKING:
    from collections.abc import Iterable

# Bytes no UTF-8 text holds, a character cut short, a tab and an escape.
ODD = st.sampled_from([b"\xff", b"\xe2\x80", b"\t", b"\x1b[0m"])
TEXT = st.text(
    st.characters(exclude_characters="\n\r", exclude_categories=["Cs"])
    | st.sampled_from("\f\v\x1c\x85\u2028\u2029"),
    max_size=8,
)
LINE: st.SearchStrategy[bytes] = st.lists(
    st.one_of(TEXT.map(str.encode), TEXT.map(str.encode), ODD), max_size=3
).map(b"".join)
LINES: st.SearchStrategy[list[bytes]] = st.lists(LINE, max_size=6)


def log(lines: Iterable[bytes]) -> bytes:
    """Write lines as a tool prints them.

    Returns:
        The bytes, each line ended.

    """
    return b"".join(line + b"\n" for line in lines)


def text(line: bytes) -> str:
    """Read a line with each byte that is no UTF-8 replaced.

    `fuzz_search.teed` alone reads a tool so, as it copies a search's log.
    Any other reader refuses such a byte (`decoded.load_text`) or shows its
    escape (`decoded.shown_text`), so a row over one uses this for lines
    that are all UTF-8, or to see that they are not.

    Returns:
        The text.

    """
    return line.decode(errors="replace")


@given(LINES)
def test_a_log_s_lines_are_the_lines_drawn(lines: list[bytes]) -> None:
    """Read back in order, each whole."""
    assert decoded.lines(text(log(lines))) == [text(line) for line in lines]
