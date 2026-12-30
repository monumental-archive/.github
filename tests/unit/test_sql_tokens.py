r"""The reader of PostgreSQL's tokens, and of its statements (#3706).

A row for each kind of token and for each text that ends inside one,
from PostgreSQL 15's documentation, 4.1 "Lexical Structure", and its
scanner, src/backend/parser/scan.l; then what a schema's readers ask of
the tokens: where a mark stands outside every bracket, the statements,
and a statement normalised.
"""

import pytest

from belt import findings, sql_tokens
from belt.sql_tokens import Kind, Token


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


@pytest.mark.parametrize(
    ("text", "marks", "pieces"),
    [
        ("a, b", [","], ["a", " b"]),
        (",", [","], ["", ""]),
        ("a b", [","], ["a b"]),
        ("a DEFAULT 1 = 2", ["default", "="], ["a ", " 1 ", " 2"]),
        ("f(a, b), c", [","], ["f(a, b)", " c"]),
        ("a[1, (2, 3), 4], b", [","], ["a[1, (2, 3), 4]", " b"]),
        ("f (a) (b)", ["("], ["f ", "a) ", "b)"]),
        ("(a, (b), c), d)", [")"], ["(a, (b), c", ", d", ""]),
        ("a /* , */ ',' \",\" $$,$$", [","], ["a /* , */ ',' \",\" $$,$$"]),
    ],
)
def test_a_split_is_at_a_mark_outside_every_bracket(
    text: str, marks: list[str], pieces: list[str]
) -> None:
    """The mark is left out, and what is beside it stands as written.

    A bracket opens after itself and closes before its partner, so either
    one is a mark outside it.
    """
    split = sql_tokens.split_at(sql_tokens.tokens(text), *marks)
    assert ["".join(token.text for token in piece) for piece in split] == pieces


def spelled(text: str) -> list[str]:
    """Spell a text's statements as they are written.

    Returns:
        Each, without its semicolon.

    """
    return [sql_tokens.spell(stmt) for stmt in sql_tokens.split_statements(text)]


@pytest.mark.parametrize(
    "body",
    [
        "f() AS $body$\nBEGIN\n  PERFORM $x$ a; $x$;\nEND\n$body$",
        "f() AS $$\nSELECT 1;\n$$",
        "f() AS 'SELECT 1; SELECT 2'",
        'f("a;" INT)',
        "f(a INT /* ; */)",
    ],
    ids=["tagged", "bare", "literal", "quoted", "comment"],
)
def test_a_semicolon_inside_a_quote_ends_no_statement(body: str) -> None:
    """Only one outside does, whatever white space follows it."""
    assert spelled(f"{body};  \nGRANT a TO b ;") == [body, "GRANT a TO b"]


def test_a_begin_atomic_body_over_several_lines_is_one_statement() -> None:
    """`BEGIN ATOMIC ... END` holds statements, and a CASE ends inside it.

    BEGIN alone, END alone and a CASE outside one hold none.
    """
    body = (
        "CREATE FUNCTION lab_f(a INT) RETURNS INT BEGIN /* one */ ATOMIC\n"
        "SELECT CASE WHEN a = 1 THEN 1 END;\n"
        "SELECT (CASE WHEN a = 1 THEN 1 END);\nSELECT 2;\nEND"
    )
    grant = "GRANT SELECT ON lab_t TO lab"
    assert spelled(f"{body};\n{grant};\n") == [body, grant]
    for word in ("begin", "atomic", "case", "end"):
        revoke = f"REVOKE ALL ON {word} FROM lab"
        assert spelled(f"{revoke}; {grant};") == [revoke, grant]


@pytest.mark.parametrize(
    "text",
    [
        "-- one\n   -- two, indented\n/* a banner */CREATE TYPE t;\n-- the end",
        "/*/ a banner */CREATE TYPE t;",
        "/**/CREATE TYPE t;",
        ";\n; CREATE TYPE t;; /* one */ ;",
    ],
    ids=["leading", "slash", "empty", "semicolons"],
)
def test_what_stands_between_statements_is_none(text: str) -> None:
    """A comment is not the statement after it, and a `;` alone ends none."""
    assert spelled(text) == ["CREATE TYPE t"]


def test_a_text_of_no_statement_has_none() -> None:
    """An empty one, and one of comments alone."""
    assert spelled("") == spelled("-- one\n/* two; */\n") == []


@pytest.mark.parametrize(
    "rest",
    [
        f"ALTER TABLE a RENAME TO {'x' * 250}",
        f"CREATE FUNCTION f({'a INT, ' * 40}z INT RETURNS INT;",
        "SELECT 1",
    ],
    ids=["statement", "bracket", "short"],
)
def test_a_text_that_ends_inside_a_statement_is_refused(rest: str) -> None:
    """Quoted from its first word, to 200: it is not a smaller text.

    No `;` in an open bracket ends a statement.
    """
    with pytest.raises(findings.RefusedError) as refused:
        sql_tokens.split_statements(f"SELECT 0;\n-- one\n{rest} ")
    assert str(refused.value) == f"unterminated statement: {rest[:200]!r}"


def test_a_statement_is_normalised_outside_its_quotes() -> None:
    """White space and comments are one space; every other token stands."""
    text = (
        "Create  /* one */ -- two\n\tTYPE\"a  b\"/**/AS ( 'c  /* d */',"
        " $$e\n  f$$ ) -- three\n;"
    )
    (stmt,) = sql_tokens.split_statements(text)
    assert sql_tokens.spell(sql_tokens.norm(stmt)) == (
        "Create TYPE\"a  b\" AS ( 'c  /* d */', $$e\n  f$$ )"
    )
