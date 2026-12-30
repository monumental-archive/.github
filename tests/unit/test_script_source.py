"""Tests for script_source.py, the belt's reader of script comments (#3838)."""

import pytest

from belt import script_source


# Each row's every comment, its line and its text with the markers removed.
@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param("a; // c", [(1, " c")], id="a line comment"),
        pytest.param("a;// c", [(1, " c")], id="a line comment after a semicolon"),
        pytest.param("a\n// b\n// c", [(2, " b"), (3, " c")], id="later lines"),
        pytest.param("a /* x */ b", [(1, " x ")], id="a block comment"),
        pytest.param("/**/", [(1, "")], id="an empty block"),
        pytest.param("/* a */ /* b */", [(1, " a "), (1, " b ")], id="two blocks"),
        pytest.param("a;/*/ x */", [(1, "/ x ")], id="a slash opens the text"),
        pytest.param('a = "*/"; /* x */', [(1, " x ")], id="a close in a string"),
        pytest.param("/* x", [(1, " x")], id="an open block"),
        pytest.param("/* a */ // b", [(1, " a "), (1, " b")], id="block then line"),
        pytest.param("a\n/* b\nc */ d", [(2, " b\nc ")], id="a block over lines"),
        pytest.param('a = "x"; // c', [(1, " c")], id="after a string"),
        pytest.param('a = "x" / 2; // c', [(1, " c")], id="a string divides"),
        pytest.param('a = "abc', [], id="an open string at the end"),
        pytest.param('"\\"" // c', [(1, " c")], id="an escaped quote"),
        pytest.param('"\\" // b"', [], id="an escaped quote hides"),
        pytest.param("a = `x` / 2; // c", [(1, " c")], id="a template divides"),
        pytest.param("a = `x`// c", [(1, " c")], id="a comment after a template"),
        pytest.param("a = `\\`x`; // c", [(1, " c")], id="an escaped backtick"),
        pytest.param("a = `\\``; // c", [(1, " c")], id="an escape then the close"),
        pytest.param(
            "a = `${{b: {c: 1}}.d + '`'}`; // c", [(1, " c")], id="nested braces"
        ),
        pytest.param(
            "a = `${`${{a: 1}.a}`}`; // c", [(1, " c")], id="a template in a template"
        ),
        pytest.param(
            "a = `${`${{a: {b: 1}}.a}`}`; // c", [(1, " c")], id="deeper braces"
        ),
        pytest.param(
            "a = `${`${{a: {b: 1}, c: '`'}.a}`}`; // c",
            [(1, " c")],
            id="a quote after inner braces",
        ),
        pytest.param(
            "a = `${`${{a: {b: 1}}.a} // c`}`;", [], id="text after inner braces"
        ),
        pytest.param("a = /x/ / 2; // c", [(1, " c")], id="a regex divides"),
        pytest.param("a = /x/; // c", [(1, " c")], id="a regex"),
        pytest.param("a = /'/; // c", [(1, " c")], id="a quote in a regex"),
        pytest.param("a = /x/// c", [(1, " c")], id="a comment after a regex"),
        pytest.param("a = /[/]/; // c", [(1, " c")], id="a slash in a class"),
        pytest.param("a = /[x]/; // c", [(1, " c")], id="a class closes"),
        pytest.param("a = /\\//; // c", [(1, " c")], id="an escaped slash"),
        pytest.param("a = /\\/'/; // c", [(1, " c")], id="an escape then a quote"),
        pytest.param("a = /x\n// c", [(2, " c")], id="an open regex ends its line"),
        pytest.param("a = /x", [], id="an open regex at the end"),
        pytest.param("/'/; // c", [(1, " c")], id="a regex opens the file"),
        pytest.param(";x / '/; // c'", [], id="a word divides"),
        pytest.param("return /'/; // c", [(1, " c")], id="a keyword takes a regex"),
        pytest.param("X = 1; // c", [(1, " c")], id="a capital is a word"),
        pytest.param("}", [], id="a lone close brace"),
        pytest.param("{/'/; // c", [(1, " c")], id="a brace takes a regex"),
        pytest.param("'\\", [], id="an escape ends the text in a string"),
        pytest.param("/\\", [], id="an escape ends the text in a regex"),
        pytest.param("*/x//", [], id="a regex after a stray close"),
        pytest.param("*/a''/*[(]\\]", [], id="a class after quotes"),
        pytest.param('("//*\n// c', [(2, " c")], id="a string opens after a paren"),
        pytest.param("//*x\n /[**/(", [(1, "*x")], id="a regex after an indent"),
        pytest.param("return /x/*/c", [], id="a regex before a star"),
        pytest.param("`/*${a}`", [], id="a template's text before its code"),
        pytest.param(
            "/**/ // c", [(1, ""), (1, " c")], id="a line comment after a space"
        ),
        pytest.param(
            'a; "*/" /* c */', [(1, " c ")], id="a close in a string before a block"
        ),
    ],
)
def test_script_comments(text: str, want: list[tuple[int, str]]) -> None:
    """Each JavaScript or TypeScript comment, nothing a literal holds."""
    assert script_source.script_comments(text) == want
