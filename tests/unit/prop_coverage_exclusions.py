"""coverage_exclusions.py's markers, on sources nobody wrote down.

The properties of `test_coverage_exclusions.py`'s fixed rows (#1548),
over generated sources in each language it reads:

- Invariance (V): a marker is a finding exactly when it is a comment,
  at the line it is written on, however its case and spacing are
  spelt; the same text inside a string literal never is, and a
  character that ends a line for Python's own split and not for git
  moves no line.
- Invariance (V): a Rust attribute and a script comment that hold a
  marker are each a finding, wherever they stand in the code and however
  they are laid out, on the line they open (#3838); quoted, neither is.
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


GO_MARKERS = ("//go:build !coverage", "// coverage:ignore")
# A pragma inside a string, and a marker quoted in code.
QUOTED_PRAGMA: list[tuple[str, str]] = [("string", "# pragma: no cover")]
QUOTED_MARKER: list[tuple[str, int]] = [("string", 0)]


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


# Go: a quoted marker is not a marker.
@given(
    st.lists(
        st.tuples(st.sampled_from(["comment", "string", "plain"]), st.integers(0, 1)),
        max_size=8,
    ),
)
@example(QUOTED_MARKER)
def test_quoted_markers_never_count(rows: list[tuple[str, int]]) -> None:
    """Every marker line is found; the same text quoted is not."""
    lines, expected = [], []
    for number, (how, pick) in enumerate(rows, start=1):
        marker = GO_MARKERS[pick]
        if how == "comment":
            lines.append(marker)
            expected.append(number)
        elif how == "string":
            lines.append(f'x := 1 s = "{marker}";')
        else:
            lines.append("x := 1 // \f\x85\u2028\r;")
    found = ce.by_line("m.go", "\n".join(lines), ce.GO_RULES)
    found_lines = [f.line for f in found]
    assert found_lines == expected, lines


# The tokens of a marker, by the rule it breaks. A space is where the
# language takes any, so a layout is what stands there.
ATTRIBUTES = [
    ("# [ coverage ( off ) ]", "rust: coverage(off)"),
    ("# ! [ cfg_attr ( coverage_nightly , coverage ( off ) ) ]", "rust: coverage(off)"),
    ("# [ cfg ( not ( coverage ) ) ]", "rust: cfg(coverage)"),
    ('# [ cfg ( any ( feature = "a]" , coverage_nightly ) ) ]', "rust: cfg(coverage)"),
    ("# ! [ cfg_attr ( coverage , x ) ]", "rust: cfg(coverage)"),
]
HINTS = [
    (f"/*{lead} {name} ignore next */", f"script: {name} ignore")
    for name in ("istanbul", "c8", "v8", "node:coverage")
    for lead in ("", "*", " why:")
]
# Code a marker stands in, and the quotes it is text in.
STANDS = {
    ".rs": ["", "fn a() {} ", "mod a { fn b() {} ", "/* a */ ", "let c = '\"'; "],
    ".ts": ["", "a(); ", "if (a) { ", "a = `${b ", "/* a */ ", 'a = /"/; '],
}
QUOTES = {
    ".rs": [('"', '"'), ('r##"', '"##'), ("// ", ""), ("/* ", " */")],
    ".ts": [("'", "'"), ("`", "`"), ("/[", "]/")],
}


@given(st.sampled_from([".rs", ".ts"]), st.data())
def test_a_marker_is_named_wherever_it_stands(suffix: str, data: st.DataObject) -> None:
    """Named once, on the line it opens; its text in quotes never."""
    markers = ATTRIBUTES if suffix == ".rs" else HINTS
    read = ce.rust if suffix == ".rs" else ce.script
    marker, rule = data.draw(st.sampled_from(markers))
    gaps = [" ", "\n", "\n    ", "\t", " \r\n"]
    laid = "".join(
        data.draw(st.sampled_from(gaps)) if char == " " else char for char in marker
    )
    above = data.draw(st.sampled_from(["", "\n", "// \f\x85\u2028\r;\n\n"]))
    stands = data.draw(st.sampled_from(STANDS[suffix]))
    line = above.count("\n") + 1
    path = f"m{suffix}"
    assert read(path, f"{above}{stands}{laid} x\n") == [ce.Finding(path, line, rule)]
    opens, closes = data.draw(st.sampled_from(QUOTES[suffix]))
    quoted = marker.replace('"', "").replace("/*", "").replace("*/", "")
    assert read(path, f"{above}a = {opens}{quoted}{closes};\n") == []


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
