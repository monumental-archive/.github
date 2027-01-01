"""coverage_exclusions.py's markers, on sources nobody wrote down.

The properties of `test_coverage_exclusions.py`'s fixed rows (#1548),
over generated sources in each language it reads:

- Invariance (V): a Python pragma is a finding exactly when it is a
  comment, at the line it is written on, however its case and spacing are
  spelt; the same text inside a string literal never is, and a
  character that ends a line for Python's own split and not for git
  moves no line.
- Invariance (V): a script or a Go file is refused exactly where it holds a
  marker's words, for any text around them and, in a script's hint, any
  white space between them (#3863).
- Invariance (V): a Rust attribute that holds a marker is a finding
  wherever it stands in the code and however it is laid out, on the line
  it opens (#3838); quoted, it is none.
- Refusal (R): `scan` reads any bytes under any suffix and answers
  with findings, never a traceback.
- Invariance (V): the command names every marker of the tracked files it
  is given, at its line, and is red for one; a file gone from the tree, or
  a submodule's directory, has none (#3658).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_exclusions as ce
from tests.support import trees
from tests.support.ended import ended


def draw_python_marker(draw: st.DrawFn) -> str:
    """Spell a Python coverage pragma the way its rule accepts.

    Returns:
        The comment text, `#` first.

    """
    word = draw(st.sampled_from(["no cover", "no branch", "nocover", "no  branch"]))
    sep = draw(st.sampled_from([":", " ", ": ", ""]))
    text = f"#{draw(st.sampled_from(['', ' ']))}pragma{sep}{word}"
    flips = draw(st.lists(st.booleans(), min_size=len(text), max_size=len(text)))
    return "".join(c.swapcase() if f else c for c, f in zip(text, flips, strict=True))


python_marker = st.composite(draw_python_marker)


# A pragma inside a string.
QUOTED_PRAGMA: list[tuple[str, str]] = [("string", "# pragma: no cover")]


# A Python pragma counts as a comment only.
@given(
    st.lists(
        st.tuples(st.sampled_from(["comment", "string", "plain"]), python_marker()),
        max_size=8,
    )
)
@example(QUOTED_PRAGMA)
def test_comments_count_strings_do_not(rows: list[tuple[str, str]]) -> None:
    """Every comment marker at its line; no string marker at all."""
    lines, expected = [], []
    for number, (how, marker) in enumerate(rows, start=1):
        if how == "comment":
            lines.append(f"x = 1  {marker}")
            expected.append(number)
        elif how == "string":
            lines.append(f"x = {marker!r}")
        else:
            lines.append("x = 1  # no marker \f\x85\u2028")
    found = ce.python("m.py", "\n".join(lines) + "\n")
    found_lines = [f.line for f in found]
    assert found_lines == expected, lines


# What may stand around a marker's words: no letter, so that no text here
# holds or breaks a word, and every mark that opens or closes a literal or a
# comment.
AROUND = st.text("/*'\"`\\<>{}()$;1 \t\f\x85\u2028\r", max_size=12)
# What may stand between a hint's two words: any white space of JavaScript's.
BETWEEN = st.text(" \t\n\v\f\r\xa0\u2028\u2029\u3000\ufeff", min_size=1, max_size=4)
TOOLS = st.sampled_from(["istanbul", "c8", "v8", "node:coverage"])
# A piece of a script: the text before, the tool and the space of a hint if it
# holds one, the text after.
type Piece = tuple[str, tuple[str, str] | None, str]
SPLIT: list[Piece] = [
    ("1", None, ""),
    ("/*", ("v8", "\n"), "*/"),
    ('"', ("c8", " "), '"'),
]


@given(st.lists(st.tuples(AROUND, st.none() | st.tuples(TOOLS, BETWEEN), AROUND)))
@example(SPLIT)
def test_a_script_is_refused_exactly_where_it_holds_a_hint(drawn: list[Piece]) -> None:
    """On the line its words start on, whatever they stand in."""
    text = ""
    expected: list[ce.Finding] = []
    for before, hint, after in drawn:
        text += before
        if hint is not None:
            tool, between = hint
            line = text.count("\n") + 1
            expected.append(ce.Finding("m.ts", line, f"script: {tool} ignore"))
            text += f"{tool}{between}ignore "
        text += f"{after};\n"
    assert ce.script("m.ts", text) == expected


@given(st.lists(st.tuples(AROUND, st.booleans(), AROUND)))
@example([("1", False, ""), ('"', True, '"')])
def test_a_go_line_is_refused_exactly_where_it_holds_the_words(
    drawn: list[tuple[str, bool, str]],
) -> None:
    """Whatever the words stand in, and nothing where there are none."""
    text = "".join(
        f"{before}{'coverage:ignore ' if marked else ''}{after};\n"
        for before, marked, after in drawn
    )
    assert ce.by_line("m.go", text, ce.GO_RULES) == [
        ce.Finding("m.go", number, "go: coverage:ignore")
        for number, (_, marked, _) in enumerate(drawn, start=1)
        if marked
    ]


# The tokens of a marker, by the rule it breaks. A space is where Rust
# takes any, so a layout is what stands there.
ATTRIBUTES = [
    ("# [ coverage ( off ) ]", "rust: coverage(off)"),
    ("# ! [ cfg_attr ( coverage_nightly , coverage ( off ) ) ]", "rust: coverage(off)"),
    ("# [ cfg ( not ( coverage ) ) ]", "rust: cfg(coverage)"),
    ('# [ cfg ( any ( feature = "a]" , coverage_nightly ) ) ]', "rust: cfg(coverage)"),
    ("# ! [ cfg_attr ( coverage , x ) ]", "rust: cfg(coverage)"),
]
# Code a marker stands in, and the quotes it is text in.
STANDS = ["", "fn a() {} ", "mod a { fn b() {} ", "/* a */ ", "let c = '\"'; "]
QUOTES = [('"', '"'), ('r##"', '"##'), ("// ", ""), ("/* ", " */")]
GAPS = [" ", "\n", "\n    ", "\t", " \r\n"]


@given(
    st.sampled_from(ATTRIBUTES),
    st.sampled_from(["", "\n", "// \f\x85\u2028\r;\n\n"]),
    st.sampled_from(STANDS),
    st.sampled_from(QUOTES),
    st.data(),
)
def test_a_rust_attribute_is_named_wherever_it_stands(
    drawn: tuple[str, str],
    above: str,
    stands: str,
    quotes: tuple[str, str],
    data: st.DataObject,
) -> None:
    """Named once, on the line it opens; its text in quotes never."""
    marker, rule = drawn
    laid = "".join(
        data.draw(st.sampled_from(GAPS)) if char == " " else char for char in marker
    )
    line = above.count("\n") + 1
    assert ce.rust("m.rs", f"{above}{stands}{laid} x\n") == [
        ce.Finding("m.rs", line, rule)
    ]
    opens, closes = quotes
    quoted = marker.replace('"', "")
    assert ce.rust("m.rs", f"{above}a = {opens}{quoted}{closes};\n") == []


# Any file, any language: findings, never a traceback.
@given(
    st.binary(max_size=200),
    st.sampled_from([".py", ".pyi", ".rs", ".ts", ".go", ".txt"]),
)
@example(b"x = '''\n# pragma: no cover\n", ".py")
@example(b"\x00# pragma: no cover\n", ".py")
def test_scan_answers_any_bytes(data: bytes, suffix: str) -> None:
    """A list of findings, each on a line the file has."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / f"m{suffix}"
        path.write_bytes(data)
        found = ce.scan(str(path))
    for finding in found:
        assert finding.line >= 1


# One file of each language, marked on its second line or not.
SOURCES = {
    "a.py": ("x = 1\n# pragma: no cover\n", "python: pragma no cover"),
    "a.rs": ("fn f() {}\n#[coverage(off)]\n", "rust: coverage(off)"),
    "a.ts": ("x();\n/* c8 ignore start */\n", "script: c8 ignore"),
    "a.go": ("// a\rb\n// coverage:ignore\n", "go: coverage:ignore"),
}


# The command over a tracked tree.
@given(
    st.dictionaries(
        st.sampled_from(sorted(SOURCES)),
        st.sampled_from(["marked", "clean", "gone", "submodule"]),
    )
)
@example({})
@example({"a.py": "clean", "a.ts": "submodule"})
def test_the_command_names_every_marker(states: dict[str, str]) -> None:
    """Red with a marker, green without, a skip with nothing tracked."""
    files: dict[str, bytes | None] = {}
    expected: list[str] = []
    for name, state in sorted(states.items()):
        text, rule = SOURCES[name]
        if state == "marked":
            files[name] = text.encode()
            expected.append(f"lint:coverage-exclusions: {name}:2: {rule}")
        elif state == "clean":
            files[name] = text.partition("\n")[0].encode()
        elif state == "gone":
            files[name] = None
    submodules = [name for name, state in states.items() if state == "submodule"]
    with trees.standing(files, submodules=submodules):
        ran = ended("lint:coverage-exclusions", lambda: ce.main([]))
    assert ran.status == int(bool(expected))
    assert ran.err.splitlines()[: len(expected)] == expected
    assert (f"{len(expected)} coverage exclusion(s)." in ran.err) == bool(expected)
    assert ("skipped" in ran.out) == ({"marked", "clean"}.isdisjoint(states.values()))
