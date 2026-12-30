r"""The reader of PostgreSQL's tokens (#3706).

A row for each kind of token and for each text that ends inside one,
from PostgreSQL 15's documentation, 4.1 "Lexical Structure", and its
scanner, src/backend/parser/scan.l.
"""

import pytest

from belt import findings
from belt.release.pgrx import sql_tokens
from belt.release.pgrx.sql_tokens import Kind, Token


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        (Kind.SPACE, " \t\n\r\f"),
        (Kind.COMMENT, '-- it\'s /* one "line" $$'),
        (Kind.COMMENT, "--"),
        (Kind.COMMENT, "/* it's\n-- two */"),
        (Kind.COMMENT, "/**/"),
        (Kind.COMMENT, "/*/ one */"),
        (Kind.COMMENT, "/* a /* nested /**/ */ one **/"),
        (Kind.QUOTED, '"a ""b"" /* \' ; \n $$"'),
        (Kind.QUOTED, 'U&"d\\0061t"'),
        (Kind.QUOTED, 'u&"a"""'),
        (Kind.STRING, "''"),
        (Kind.STRING, "'it''s -- \"one\" \n $$'"),
        (Kind.STRING, "'a\\'"),
        (Kind.STRING, r"E'it\'s \\'"),
        (Kind.STRING, "e'it''s\\\n'"),
        (Kind.STRING, r"E'\\'''"),
        (Kind.STRING, "E'a' \t-- it's\n -- two\n 'b\\'c'\r'd'"),
        (Kind.STRING, "B'01'"),
        (Kind.STRING, "b'01'"),
        (Kind.STRING, "X'1F'"),
        (Kind.STRING, "x'1f'"),
        (Kind.STRING, "U&'d\\0061t'"),
        (Kind.STRING, "u&'\\'"),
        (Kind.STRING, "$$it's $1 $a$ \n;$$"),
        (Kind.STRING, "$a_1$ $$ $A_1$ $b$a_1$"),
        (Kind.STRING, "$é$ $$ $é$"),
        (Kind.WORD, "Create"),
        (Kind.WORD, "_a1$$b$"),
        (Kind.WORD, "é\u2028"),
        (Kind.OTHER, ";"),
        (Kind.OTHER, "$"),
        (Kind.OTHER, "1"),
    ],
)
def test_a_token_is_read_whole(kind: Kind, text: str) -> None:
    """Alone, and with a semicolon on each side."""
    # A line comment runs on to its newline, which is not its own.
    end = "\n;" if text.startswith("--") else ";"
    assert next(sql_tokens.tokens(text + end)) == Token(kind, text)
    assert list(sql_tokens.tokens(f";{text}")) == [
        Token(Kind.OTHER, ";"),
        Token(kind, text),
    ]


@pytest.mark.parametrize(
    ("text", "apart"),
    [
        ("a--b\rc", ["a", "--b", "\r", "c"]),
        ("+/*b*/c", ["+", "/*b*/", "c"]),
        ("e 'a\\'b", ["e", " ", "'a\\'", "b"]),
        ("note'a'", ["note", "'a'"]),
        ("'a'\n'b\\'", ["'a'", "\n", "'b\\'"]),
        (r"E'a' 'b\'", ["E'a'", " ", r"'b\'"]),
        ("E'a' -- 'b'", ["E'a'", " ", "-- 'b'"]),
        ("$1$$a$$", ["$", "1", "$$a$$"]),
        ("$1a$", ["$", "1", "a$"]),
        ("a\u00a0b\vc", ["a\u00a0b", "\v", "c"]),
        ("U & 'a'", ["U", " ", "&", " ", "'a'"]),
        ("", []),
    ],
)
def test_a_text_is_read_token_by_token(text: str, apart: list[str]) -> None:
    """What stands beside a token is no part of it."""
    assert [token.text for token in sql_tokens.tokens(text)] == apart


@pytest.mark.parametrize(
    ("opener", "text"),
    [
        ("/*", "/* a"),
        ("/*", "/*/"),
        ("/*", "/* a /* b */"),
        ('"', '"a""'),
        ('U&"', 'U&"a'),
        ("'", "'a''"),
        ("E'", r"E'a\'"),
        ("e'", "e'a\\"),
        ("E'", "E'a'\n'b\\'"),
        ("B'", "B'01"),
        ("x'", "x'1f"),
        ("u&'", "u&'a"),
        ("$$", "$$ $a$"),
        ("$a$", "$a$ $A$ $$"),
    ],
)
def test_a_text_that_ends_inside_a_token_is_refused(opener: str, text: str) -> None:
    """The refusal names what opened, its line, and what follows, to 200."""
    for tail in ("", "x" * 250):
        with pytest.raises(findings.RefusedError) as refused:
            list(sql_tokens.tokens(f"\n\na 'b\n' {text}{tail}"))
        assert str(refused.value) == (
            f"{opener} opened at line 4 is never closed: {(text + tail)[:200]!r}"
        )


def test_white_space_and_comments_are_blank() -> None:
    """PostgreSQL reads a comment as white space, and nothing else."""
    blank = [kind for kind in Kind if Token(kind, "a").blank]
    assert blank == [Kind.SPACE, Kind.COMMENT]


def test_a_word_alone_is_folded_in_ascii() -> None:
    """A quoted name, a literal and a letter past ASCII keep their case."""
    folded = [token.folded for token in sql_tokens.tokens("""AbZ_É "A" 'A' $A$B$A$""")]
    assert folded == ["abz_É", " ", '"A"', " ", "'A'", " ", "$A$B$A$"]
