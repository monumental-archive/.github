"""Read SQL as PostgreSQL's tokens, and those as its statements (#3706).

The belt's one reader of SQL (#3828): the pgrx upgrade deriver
(belt/release/pgrx/upgrade_script.py) and the schema snapshot
(belt/pg_schema.py) both ask it.

The lexical structure is PostgreSQL 15's, the oldest major the org builds
(docker/pgrx-base-images.toml): its documentation, 4.1 "Lexical
Structure", and where that is silent its scanner,
src/backend/parser/scan.l. Backslashes are plain in a string constant
without an `E`, as under `standard_conforming_strings`, on by default.

A reader of a schema asks its questions of these tokens and never of the
text, so a comma, a bracket, a semicolon or a comment's mark inside a
quote is never taken for one outside it.
"""

import enum
import itertools
import re
import string
from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

# A dollar quote's tag. It is an unquoted identifier that holds no `$`.
TAG = r"\$(?:[A-Za-z_\x80-\U0010FFFF][A-Za-z0-9_\x80-\U0010FFFF]*)?\$"
# The body of a quote is possessive: a doubled quote is never given back
# to be read as a close.
ESCAPED = r"'(?:[^'\\]|\\.|'')*+'"
# White space that holds a newline: a quote after it goes on with the
# constant before it.
GAP = r"(?:[ \t\f]|--[^\n\r]*)*+[\n\r](?:[ \t\n\r\f]|--[^\n\r]*[\n\r])*+"
# `block` and `unclosed` are the openers no pattern reads to a close: a
# block comment nests, so `_comment_end` finds its own, and a quote is
# `unclosed` where no pattern of a whole one took it. An `E` constant
# that goes on after a newline is one token, because a backslash there
# still escapes.
TOKEN = re.compile(
    rf"""
      (?P<space>[ \t\n\r\f]+)
    | (?P<comment>--[^\n\r]*)
    | (?P<block>/\*)
    | (?P<quoted>(?:[Uu]&)?"(?:[^"]|"")*+")
    | (?P<string>
          [Ee]{ESCAPED}(?:{GAP}{ESCAPED})*+(?!{GAP}')
        | (?:[BbXx]|[Uu]&)?'(?:[^']|'')*+'
        | (?P<tag>{TAG}).*?(?P=tag)
      )
    | (?P<unclosed>(?:[Uu]&)?"|(?:[BbEeXx]|[Uu]&)?'|{TAG})
    | (?P<word>[A-Za-z_\x80-\U0010FFFF][A-Za-z0-9_$\x80-\U0010FFFF]*)
    | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL,
)
COMMENT_MARK = re.compile(r"(?P<opens>/\*)|\*/")
# PostgreSQL folds an unquoted identifier's ASCII letters alone in UTF-8.
FOLD = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
# What a bracket is closed by. An SQL-standard function body, `BEGIN
# ATOMIC ... END`, holds whole statements and is one too, and so is a
# `CASE ... END` in it (`split_at`).
CLOSED_BY = {"(": ")", "[": "]"}


class Kind(enum.StrEnum):
    """What a token is, by the name of the group that reads it."""

    SPACE = "space"
    COMMENT = "comment"
    # A quoted identifier.
    QUOTED = "quoted"
    # A string constant, in any of its forms, dollar-quoted among them.
    STRING = "string"
    # A key word or an unquoted identifier.
    WORD = "word"
    # Any other character, alone.
    OTHER = "other"


@dataclass(frozen=True)
class Token:
    """One token, as it is written."""

    kind: Kind
    text: str

    @property
    def blank(self) -> bool:
        """Say whether PostgreSQL reads it as white space, as it does a comment."""
        return self.kind in {Kind.SPACE, Kind.COMMENT}

    @property
    def folded(self) -> str:
        """Spell it as PostgreSQL compares it: a word in lower case."""
        return self.text.translate(FOLD) if self.kind is Kind.WORD else self.text


def _unclosed(text: str, at: int, opener: str) -> str:
    """Say that a text ends inside what opens at `at`.

    Returns:
        The opener, its line, and what follows from it.

    """
    line = text[:at].count("\n") + 1
    return f"{opener} opened at line {line} is never closed: {text[at : at + 200]!r}"


def _comment_end(text: str, opener: re.Match[str]) -> int:
    """Find where the block comment of an `opener` ends, those in it read.

    Returns:
        The index after its close.

    Raises:
        findings.RefusedError: it is never closed.

    """
    depth = 1
    for mark in COMMENT_MARK.finditer(text, opener.end()):
        depth += 1 if mark["opens"] else -1
        if depth == 0:
            return mark.end()
    raise findings.RefusedError(_unclosed(text, opener.start(), opener[0]))


def tokens(text: str) -> Iterator[Token]:
    """Read a text's tokens, which joined are the text.

    Yields:
        Each token, in order.

    Raises:
        findings.RefusedError: the text ends inside a quote or a comment.

    """
    at = 0
    while found := TOKEN.match(text, at):
        if found["unclosed"]:
            raise findings.RefusedError(_unclosed(text, at, found["unclosed"]))
        if found["block"]:
            token = Token(Kind.COMMENT, text[at : _comment_end(text, found)])
        else:
            kind = next(kind for kind in Kind if found[kind] is not None)
            token = Token(kind, found[0])
        yield token
        at += len(token.text)


def split_at(read: Iterable[Token], *marks: str) -> list[list[Token]]:
    """Split tokens at each of the `marks` that stands outside every bracket.

    Returns:
        The pieces, the marks left out: one more than there are marks.

    """
    pieces: list[list[Token]] = [[]]
    closers: list[str] = []
    words: list[str] = []
    for token in read:
        if token.blank:
            pieces[-1].append(token)
            continue
        word = token.folded
        words.append(word)
        if closers and word == closers[-1]:
            closers.pop()
        if word in marks and not closers:
            pieces.append([])
        else:
            pieces[-1].append(token)
        if word in CLOSED_BY:
            closers.append(CLOSED_BY[word])
        elif words[-2:] == ["begin", "atomic"] or (word == "case" and "end" in closers):
            closers.append("end")
    return pieces


def spell(read: Iterable[Token]) -> str:
    """Spell tokens as they are written.

    Returns:
        Their text, no space around it.

    """
    return "".join(token.text for token in read).strip(" ")


def split_statements(text: str) -> list[list[Token]]:
    """Split a text at the semicolons that end its statements.

    The comments before a statement are not the statement, and a
    semicolon alone ends none.

    Returns:
        The statements, from their first word to before their semicolon.

    Raises:
        findings.RefusedError: the text ends inside a statement.

    """
    *stmts, rest = (
        list(itertools.dropwhile(lambda token: token.blank, piece))
        for piece in split_at(tokens(text), ";")
    )
    if rest:
        raise findings.RefusedError(f"unterminated statement: {spell(rest)[:200]!r}")
    return [stmt for stmt in stmts if stmt]


def norm(stmt: list[Token]) -> list[Token]:
    """Normalise a statement: no comments, one space for white space.

    Every other token stays as written, so two literals that differ are
    two statements. The first is one of them: a statement starts with a
    word.

    Returns:
        The statement as two schemas are compared by it.

    """
    normal: list[Token] = []
    for token in stmt:
        if not token.blank:
            normal.append(token)
        elif not normal[-1].blank:
            normal.append(Token(Kind.SPACE, " "))
    return normal
