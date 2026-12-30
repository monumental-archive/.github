"""biome_suppressions.py's lexers, on sources nobody wrote down.

The properties of `test_biome_suppressions.py`'s fixed rows (#3658):

- Invariance (V): over a source drawn from comments, and from strings,
  templates, regexes and divisions that hold a comment's marks,
  `script_comments` and `plain_comments` read exactly the comments, each
  at its line, and `wide_ignores` names exactly the ones that open with a
  wide form.
- Invariance (V): over any text of a language's own marks, every comment
  read is in the text, at the line it is given, and every scan ends.
- Refusal (R): the command names each wide ignore in the files piped to
  it, and each file that is not UTF-8, all in one run; a path gone from
  the tree is passed over.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
from pathlib import Path
from typing import override

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import biome_suppressions as bs
from tests.support import trees
from tests.support.ended import ended

TASK = "lint:biome"
FORM = st.sampled_from([
    "biome-ignore-all",
    "biome-ignore-start",
    "biome-ignore-end",
])
Comments = list[tuple[int, str]]


class Shape:
    """A piece of source, its comments and its wide ignores by offset."""

    def __init__(self, text: str, comments: Comments, wide: list[int]) -> None:
        """Take the text with `@` for the form: each comment, each ignore's line."""
        self.text = text
        self.comments = comments
        self.wide = wide

    @override
    def __repr__(self) -> str:
        """Show the text, for Hypothesis's report of a failing example."""
        return f"Shape({self.text!r})"


LINE = Shape("// @ x", [(0, " @ x")], [0])
BLOCK = Shape("/* @ */", [(0, " @ ")], [0])
DOC = Shape("/**\n * a\n * @ b\n */", [(0, "*\n * a\n * @ b\n ")], [2])
# Characters that end a line for Python's own split, and none for git.
UNENDED = Shape("/* \f\x85\u2028\r */", [(0, " \f\x85\u2028\r ")], [])
LATER = Shape("/* see @ */", [(0, " see @ ")], [])
LONGER = Shape("/* @-x */", [(0, " @-x ")], [])
NARROW = Shape("/* biome-ignore a: b */", [(0, " biome-ignore a: b ")], [])
CODE = [
    Shape("a = '/* @ */';", [], []),
    Shape("a = '\\'// @';", [], []),
    Shape('a = "// @\\\n// @";', [], []),
    Shape("a = 'open\n/* @ */;", [(1, " @ ")], [1]),
    Shape("a = `\n// @ $ \\` \\${ /* @ */`;", [], []),
    Shape("a = `${b /* @ */}// @`;", [(0, " @ ")], [0]),
    Shape("a = `${{b: {}} /* @ */}// @`;", [(0, " @ ")], [0]),
    Shape("a = `${`// @`}\n${1}`; // @", [(1, " @")], [1]),
    Shape("a = /[/*] @ \\//;", [], []),
    Shape("return /'/; /* @ */", [(0, " @ ")], [0]),
    Shape("a = b / c; /* @ */ d / e;", [(0, " @ ")], [0]),
    Shape("a = (b) / '/* @ */' / c[0] / 2;", [], []),
    Shape("if (a) { b } /* @ */", [(0, " @ ")], [0]),
]
SCRIPT = [LINE, BLOCK, DOC, UNENDED, LATER, LONGER, NARROW, *CODE]
JSON = [
    LINE,
    BLOCK,
    DOC,
    UNENDED,
    LATER,
    NARROW,
    Shape('{"a": "// @ \\" /* @ */"}', [], []),
]
CSS = [
    BLOCK,
    DOC,
    UNENDED,
    LATER,
    Shape("a { b: '/* @ */' }", [], []),
    Shape('a { b: "/* @ */" }', [], []),
]
GRAPHQL = [
    Shape("# @ x", [(0, " @ x")], [0]),
    Shape("# see @", [(0, " see @")], []),
    Shape("# \f\x85\u2028\r;", [(0, " \f\x85\u2028\r;")], []),
    Shape('"""\n# @\n"""', [], []),
    Shape('a(b: "# @")', [], []),
]
LANGUAGES = {
    ".ts": SCRIPT,
    ".JSX": SCRIPT,
    ".jsonc": JSON,
    ".css": CSS,
    ".gql": GRAPHQL,
}
SOURCE = st.sampled_from(sorted(LANGUAGES)).flatmap(
    lambda suffix: st.tuples(
        st.just(suffix), st.lists(st.sampled_from(LANGUAGES[suffix]), max_size=6)
    )
)


def written(shapes: list[Shape], form: str) -> tuple[str, Comments, Comments]:
    """Write the shapes, a line break after each.

    Returns:
        The source, its comments, and its wide ignores.

    """
    text = ""
    comments: Comments = []
    wide: Comments = []
    for shape in shapes:
        line = text.count("\n") + 1
        text += shape.text.replace("@", form) + "\n"
        comments += [
            (line + at, said.replace("@", form)) for at, said in shape.comments
        ]
        wide += [(line + at, form) for at in shape.wide]
    return text, comments, wide


@given(SOURCE, FORM)
@example((".ts", SCRIPT), "biome-ignore-all")
@example((".jsonc", JSON), "biome-ignore-all")
@example((".css", CSS), "biome-ignore-all")
@example((".gql", GRAPHQL), "biome-ignore-all")
def test_exactly_the_comments_and_the_wide_ignores(
    drawn: tuple[str, list[Shape]], form: str
) -> None:
    """Never the text of a string, a template or a regex."""
    suffix, shapes = drawn
    text, comments, wide = written(shapes, form)
    path = Path(f"a{suffix}")
    assert bs.comments(path, text) == comments
    assert bs.wide_ignores(path, text) == wide
    assert bs.wide_ignores(Path("a.txt"), text) == []


@given(
    st.sampled_from(sorted(LANGUAGES)),
    st.text("/*#'\"`\\${}[]() \n\f\u2028\rab", max_size=60),
)
@example(".ts", "/*")
@example(".ts", "`${`")
def test_every_comment_read_is_where_it_is_said(suffix: str, text: str) -> None:
    """Whatever is left open, the scan ends and says nothing untrue."""
    for line, said in bs.comments(Path(f"a{suffix}"), text):
        assert "\n".join(text.split("\n")[line - 1 :]).find(said) >= 0


@given(
    st.lists(
        st.one_of(SOURCE, st.sampled_from(["gone", "not UTF-8"])),
        max_size=4,
    ),
    FORM,
)
@example(["gone", "not UTF-8", (".ts", [LINE])], "biome-ignore-all")
def test_every_path_is_judged_in_one_run(
    drawn: list[tuple[str, list[Shape]] | str], form: str
) -> None:
    """A refusal hides no other file's; what is no file is passed over."""
    files: dict[str, bytes] = {}
    names: list[str] = []
    expected: list[str] = []
    unread: list[str] = []
    for at, each in enumerate(drawn):
        if isinstance(each, tuple):
            text, _, wide = written(each[1], form)
            names.append(f"{at}{each[0]}")
            files[names[-1]] = text.encode()
            expected += [f"  {names[-1]}:{line}: {said}" for line, said in wide]
            continue
        names.append(f"{at}.ts")
        if each == "not UTF-8":
            files[f"{at}.ts"] = b"// biome-ignore-all\xff"
            unread.append(f"{TASK}: {at}.ts: not UTF-8: byte 19 cannot be decoded")
    piped = io.StringIO("".join(f"{name}\0" for name in names))
    with trees.standing(files), pytest.MonkeyPatch.context() as patched:
        patched.setattr("sys.stdin", piped)
        ran = ended(TASK, lambda: bs.main([]))
    said = ran.err.splitlines()
    assert (ran.status, ran.out) == (int(bool(expected or unread)), "")
    assert said[: len(unread)] == unread
    assert [line for line in said if line in expected] == expected
    assert (f"{TASK}: {bs.HEAD}" in said) == bool(expected)
