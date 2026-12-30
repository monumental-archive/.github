"""script_source.py's comments, on sources nobody wrote down (#3838).

- Invariance (V): over a source drawn from comments, and from strings,
  templates, regexes and divisions that hold a comment's marks,
  `script_comments` reads exactly the comments, each at its line.
- Invariance (V): over any text of the language's own marks, every comment
  read is in the text, at the line it is given, and the scan ends.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import script_source

# A piece of source, and its comments, each by the lines before it.
Source = tuple[str, list[tuple[int, str]]]
SOURCES: list[Source] = [
    ("// a // b", [(0, " a // b")]),
    ("/* a // b */", [(0, " a // b ")]),
    ("/**\n * a\n * b\n */", [(0, "*\n * a\n * b\n ")]),
    # Characters that end a line for Python's own split, and none for git.
    ("/* \f\x85\u2028\r */", [(0, " \f\x85\u2028\r ")]),
    ("a = '/* x */';", []),
    ("a = '\\'// x';", []),
    ('a = "// x\\\n// x";', []),
    ("a = 'open\n/* x */;", [(1, " x ")]),
    ("a = `\n// x $ \\` \\${ /* x */`;", []),
    ("a = `${b /* x */}// x`;", [(0, " x ")]),
    ("a = `${{b: {}} /* x */}// x`;", [(0, " x ")]),
    ("a = `${`// x`}\n${1}`; // x", [(1, " x")]),
    ("a = /[/*] x \\//;", []),
    ("return /'/; /* x */", [(0, " x ")]),
    ("a = b / c; /* x */ d / e;", [(0, " x ")]),
    ("a = (b) / '/* x */' / c[0] / 2;", []),
    ("if (a) { b } /* x */", [(0, " x ")]),
]


@given(st.lists(st.sampled_from(SOURCES), max_size=6))
@example(SOURCES)
def test_exactly_the_comments(drawn: list[Source]) -> None:
    """Never the text of a string, a template or a regex."""
    text = ""
    comments: list[tuple[int, str]] = []
    for source, held in drawn:
        line = text.count("\n") + 1
        text += f"{source}\n"
        comments += [(line + at, said) for at, said in held]
    assert script_source.script_comments(text) == comments


@given(st.text("/*#'\"`\\${}[]() \n\f\u2028\rab", max_size=60))
@example("/*")
@example("`${`")
def test_every_comment_read_is_where_it_is_said(text: str) -> None:
    """Whatever is left open, the scan ends and says nothing untrue."""
    for line, said in script_source.script_comments(text):
        assert "\n".join(text.split("\n")[line - 1 :]).find(said) >= 0
