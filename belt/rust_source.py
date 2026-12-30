"""The attributes of a Rust source, as rustc reads them (#3838).

`attributes` is the belt's one reader of them, inner and outer. It reads
the code and not the lines: an attribute stands anywhere an item does and
is laid out as its writer or rustfmt likes, which breaks a long
`#![cfg_attr(…)]` across lines, and a doc comment, a string or a block
comment can hold the text `#![allow(` without being an attribute.
"""

import re
from dataclasses import dataclass

# What is not code: a block comment's opener (the comment is nested, so
# `_nest_end` finds its close), a line comment, or a string or char. A
# string that is not closed runs to the end of the text, as an unclosed
# comment does; a quote that opens no char literal is a lifetime's. A
# raw string's prefix opens no literal inside a word, and Rust's
# identifiers are Unicode (`let é = 1;` compiles), so a word is what
# `\w` matches.
NOT_CODE = re.compile(
    r"""
      (?P<block>/\*)
    | //[^\n]*                                              # a line comment
    | (?<!\w)[bc]?r(?P<hashes>\#*)".*?(?:"(?P=hashes)|\Z)  # a raw string
    | "(?:[^"\\]|\\.)*"?                                   # a string, escapes honoured
    | '(?:\\.[^']*'|[^\\]')                                # a char literal
    """,
    re.VERBOSE | re.DOTALL,
)
# The marks of the two things that nest: a block comment, once open, and
# an attribute's brackets.
COMMENT_MARK = re.compile(r"(?P<opens>/\*)|\*/")
BRACKET = re.compile(r"(?P<opens>\[)|\]")
ATTRIBUTE = re.compile(r"#\s*!?\s*\[")
# The keyword of a module item: `r#mod` is a name, `$mod` a macro's
# variable. An item's head holds none of `;{}!`, so a `mod` past one of
# them is another item's, or a macro's token.
MODULE = r"(?<![#$])\bmod\b"
MODULE_AHEAD = re.compile(rf"[^;{{}}!]*{MODULE}")
MODULE_OPENED = re.compile(rf"{MODULE}[^;{{}}!]*\{{\Z")
# Where a piece of a text starts and ends.
Span = tuple[int, int]


@dataclass(frozen=True)
class Attribute:
    """One attribute of a Rust source, `#![…]` where `inner`, else `#[…]`.

    `line` is where it opens. `module` says that it stands on a module or
    a crate, and not on one item. `code` is its text with every comment and
    literal blank, so `allow(` inside a reason or a doc string is never
    read as the attribute's own; `said` is its text as written, on one
    line.
    """

    line: int
    inner: bool
    module: bool
    code: str
    said: str


def _nest_end(text: str, start: int, marks: re.Pattern[str]) -> int:
    """Find where a nest whose opener ends at `start` is closed.

    The opener is depth one, and each of the `marks` after it raises or
    lowers it.

    Returns:
        The index after its close, or the end of the text.

    """
    depth = 1
    for mark in marks.finditer(text, start):
        depth += 1 if mark.lastgroup == "opens" else -1
        if depth == 0:
            return mark.end()
    return len(text)


def _blanked(text: str, spans: list[Span]) -> str:
    """Blank the `spans` of a text.

    Returns:
        The text with each of them as many spaces, so an index into one
        is an index into the other.

    """
    chars = list(text)
    for start, stop in spans:
        chars[start:stop] = " " * (stop - start)
    return "".join(chars)


def _code(text: str) -> str:
    """Blank every comment and literal of a source.

    Returns:
        What `_blanked` leaves of it.

    """
    spans: list[Span] = []
    end = 0
    while (found := NOT_CODE.search(text, end)) is not None:
        end = found.end()
        if found.lastgroup == "block":
            end = _nest_end(text, end, COMMENT_MARK)
        spans.append((found.start(), end))
    return _blanked(text, spans)


def _on_module(items: str, span: Span, *, inner: bool) -> bool:
    """Say whether the attribute at `span` stands on a module or a crate.

    `items` is the source's code with every attribute blank, so what is
    beside an attribute is its item's, whatever other attributes stand
    between. An outer attribute's item is the one ahead. An inner one's
    is the one whose body it opens, and the file where it opens none.

    Returns:
        True for a `mod`, in either form, and for a file.

    """
    start, end = span
    if not inner:
        return MODULE_AHEAD.match(items, end) is not None
    before = items[:start].rstrip()
    return not before.endswith("{") or MODULE_OPENED.search(before) is not None


def attributes(text: str) -> list[Attribute]:
    """Read every attribute of a source, inner and outer, in its order.

    Returns:
        Each one whole: an attribute ends at the `]` that closes its
        own `[`, and what is written inside it is its own.

    """
    code = _code(text)
    found: list[tuple[Span, bool]] = []
    end = 0
    while (opener := ATTRIBUTE.search(code, end)) is not None:
        end = _nest_end(code, opener.end(), BRACKET)
        found.append(((opener.start(), end), "!" in opener.group()))
    items = _blanked(code, [span for span, _ in found])
    return [
        Attribute(
            line=text[:start].count("\n") + 1,
            inner=inner,
            module=_on_module(items, (start, end), inner=inner),
            code=code[start:end],
            said=" ".join(text[start:end].split()),
        )
        for (start, end), inner in found
    ]
