"""Tests for rust_source.py, the belt's reader of Rust attributes (#3838).

Where text that reads `#![allow(` is not an attribute (a comment, a doc
comment, a string, a raw string, a char), where an attribute ends, what
its `code` leaves out, and what it stands on.
"""

import pytest

from belt.rust_source import Attribute, attributes


def said(text: str) -> list[tuple[int, str]]:
    """Read a source's attributes.

    Returns:
        The line and the words of each.

    """
    return [(each.line, each.said) for each in attributes(text)]


# Every attribute is read once, whole, inner or outer.
def test_inner_and_outer_attributes_are_read_in_source_order() -> None:
    """Each with its line, its kind, its bare code and its own words."""
    text = (
        '#![doc = "a]b"]\n'
        "#[derive(Debug)] #[cfg(\n    test, // why\n)]\n"
        "struct S([u8; 2]);\n"
    )
    assert attributes(text) == [
        Attribute(
            1,
            inner=True,
            module=True,
            code="#![doc =      ]",
            said='#![doc = "a]b"]',
        ),
        Attribute(
            2,
            inner=False,
            module=False,
            code="#[derive(Debug)]",
            said="#[derive(Debug)]",
        ),
        Attribute(
            2,
            inner=False,
            module=False,
            code="#[cfg(\n    test,       \n)]",
            said="#[cfg( test, // why )]",
        ),
    ]


def test_a_comment_inside_the_opener_is_whitespace() -> None:
    """`# /* a */ ! /* b */ [allow(x)]` is the same attribute to rustc."""
    text = "# /* a */ ! /* b */ [allow(x)]"
    assert said(text) == [(1, text)]


def test_spacing_inside_the_opener_is_still_an_attribute() -> None:
    """`# ! [allow (x)]` is the same attribute to rustc."""
    assert said("# ! [allow (x)]\n") == [(1, "# ! [allow (x)]")]


# Text that is not code, each closed exactly where Rust closes it: the
# allow written right after it is found, at its line, and nothing in it.
DECOYS = [
    "//! #![allow(dead_code)]\n",
    "// #![allow(dead_code)]\n",
    "/* outer /* #![allow(x)] */ still #![allow(y)] */",
    "/* ends where its close does *//",
    "/**/",
    '"#![allow(x)] \\" #![allow(y)]"',
    '"a\\\\"',
    '"two\nlines #![allow(x)]"',
    'r"#![allow(x)]"',
    'r#"#![allow(x)] " #![allow(y)]"#',
    'br"#![allow(x)]"',
    'cr##"#![allow(x)] "# #![allow(y)]"##',
    "'#'",
    "'\"'",
    "'\\''",
    "'\\\\'",
    "'\\u{1F600}'",
    "b'\"'",
    "fn g<'a>(x: &'a str) -> &'a str { x }",
    "'outer: loop {}",
    "let é = 1;\n",
]


@pytest.mark.parametrize("decoy", DECOYS)
def test_text_in_comments_and_literals_is_not_an_attribute(decoy: str) -> None:
    """Comments, strings, raw strings, chars, lifetimes, Unicode words."""
    assert said(f"{decoy}#![allow(z)]") == [(decoy.count("\n") + 1, "#![allow(z)]")]


def test_brackets_inside_an_attribute_are_its_own() -> None:
    """The attribute ends at the `]` that closes its own `[`."""
    text = "#![cfg_attr(any(), allow(x), x = [[1], [2]])]\nfn f() {}\n"
    assert said(text) == [(1, "#![cfg_attr(any(), allow(x), x = [[1], [2]])]")]


def test_an_inner_opener_inside_an_attribute_opens_its_own_bracket() -> None:
    """`#![` in an attribute's tokens is a `[` of the attribute's own.

    Its `]` does not close the attribute, and the `allow(` after it is
    the attribute's.
    """
    text = "#![attr(#![x], allow(y))]\n"
    assert said(text) == [(1, "#![attr(#![x], allow(y))]")]


def test_a_raw_identifier_is_not_a_raw_string() -> None:
    """`r#allow` is a name; the attribute after it is still read."""
    text = "fn r#allow() {}\n#![allow(x)]\n"
    assert said(text) == [(2, "#![allow(x)]")]


def test_a_word_is_read_whole() -> None:
    """A raw string cannot open inside a word, as rustc reads it.

    Before edition 2021 `xr"…"` is the name `xr` and a plain string,
    whose escaped quote does not end it; read from the `r`, it would be
    a raw string that ends there, and `allow(x)` after it code.
    """
    text = '#![attr(xr"\\"allow(x)")]\n#![allow(z)]\n'
    assert said(text) == [
        (1, '#![attr(xr"\\"allow(x)")]'),
        (2, "#![allow(z)]"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "/* open #![allow(x)]",
        '"open #![allow(x)]',
        "'\\",
        'r#"open " #![allow(x)]',
        "#![allow(x",
    ],
)
def test_unterminated_input_ends_the_scan(text: str) -> None:
    """An unclosed comment, string, char or attribute ends cleanly."""
    want = [(1, "#![allow(x")]
    assert (want if text.startswith("#!") else []) == said(text)


@pytest.mark.parametrize(
    ("text", "module"),
    [
        ("#[a]\n#[b]\npub mod r#mod;\n", [True, True]),
        ("#[a]\nfn f() {}\nmod m;\n", [False]),
        ("fn f() {}\n#![a]\n", [True]),
        ("mod m { #![a] }\n", [True]),
        ("mod m {} fn f() { #![a] }\n", [False]),
    ],
    ids=[
        "ahead of a module",
        "ahead of a function",
        "at the top of a file",
        "in a module's body",
        "in a function's body",
    ],
)
def test_what_an_attribute_stands_on(text: str, module: list[bool]) -> None:
    """A module or a crate, and not one item, by either spelling."""
    assert [each.module for each in attributes(text)] == module
