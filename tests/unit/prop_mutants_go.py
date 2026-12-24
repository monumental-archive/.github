"""mutants_go.py's readers and survivor classes, on inputs nobody wrote.

The properties of `test_mutants_go.py`'s fixed rows (#1555), over
generated Go files, coverage profiles and gomu results:

- Round trip (T): a `//mutants:equivalent` comment in a file's text
  reads back as its path, line, mutator, column, original, written text
  and reason, and names its own line as the site when code precedes it,
  the first line below that is not a record alone when it stands alone;
  a line without one reads as nothing.
- Round trip (T): the word that spells a mutant's text holds no
  whitespace and decodes back to the text, for any text, so no two
  texts share one.
- Round trip (T): a `set`-mode profile's executed blocks read back as
  line ranges under the file's path from the root; a block never
  executed, or in a package outside the shard, is dropped.
- Invariance (V): a path relative to the root and back is the path.
- Invariance (V): a surviving mutant on a covered line with a sound
  record that names it at its site is explained, without one it
  survives, however near another record comes (its line, mutator,
  column, original or written text alone may differ), and on an uncovered line it
  is not covered, whatever order the records come in.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re

from hypothesis import given
from hypothesis import strategies as st

from belt import mutants_go as mg
from belt.typed_std import group, required

# A Go module's file paths: no `:` (module zips refuse one), no spaces.
SEGMENT = st.from_regex(r"[a-z][a-z0-9_.-]{0,6}", fullmatch=True)
PATH = st.lists(SEGMENT, min_size=1, max_size=3).map(lambda p: "/".join(p) + ".go")
KIND = st.from_regex(r"[A-Z][A-Za-z]{2,10}", fullmatch=True)
REASON = st.from_regex(r"[a-z][a-z ,.]{0,30}", fullmatch=True).map(str.strip)
CODE = st.sampled_from(["", "\t", "\tx := a + b ", "\treturn n "])
COLUMN = st.integers(1, 200)
# A mutant's text, as a record spells it.
TEXT = st.one_of(
    st.sampled_from(["<=", "!=", "-", "", '"a b"', '"ab"', r"\0"]), st.text(max_size=4)
).map(mg.word)
NAME = st.builds(mg.Name, KIND, COLUMN, TEXT, TEXT)
# A mutant of a file: its line, and its name there.
PLACED = st.tuples(st.integers(1, 200), NAME)
Placed = tuple[int, mg.Name]
Line = tuple[str, mg.Name, str] | None
Profile = tuple[str, dict[str, str], dict[str, list[range]]]


WORDED = re.compile(r"\\(?:u(?P<code>[0-9a-f]{4})|(?P<sign>.))")
SIGNS = {"s": " ", "t": "\t", "n": "\n", "r": "\r", "\\": "\\", "0": ""}


def text_of(word: str) -> str:
    """Decode the word that spells a mutant's text: `mg.word`'s inverse.

    Returns:
        The text.

    """

    def meant(escape: re.Match[str]) -> str:
        code = group(escape, "code")
        return chr(int(code, 16)) if code else SIGNS[required(escape, "sign")]

    return WORDED.sub(meant, word)


# Any text, whitespace of every kind and backslashes among it.
@given(st.one_of(st.text(), st.text(alphabet=" \t\n\r\f\v\x85\u2028\\0stu")))
def test_a_word_decodes_to_its_text(text: str) -> None:
    """One word, and the text again from it."""
    word = mg.word(text)
    assert word.split() == [word]
    assert text_of(word) == text


# A record in a file reads back as the comment written.
@given(
    PATH,
    st.lists(
        st.one_of(st.none(), st.tuples(CODE, NAME, REASON)),
        max_size=8,
    ),
)
def test_records_read_back(path: str, lines: list[Line]) -> None:
    """Every field and its site; a plain line is no record."""
    text = "".join(
        "\tx++\n"
        if line is None
        else f"{line[0]}{mg.MARK} {line[1].spelled} {line[2]}\n"
        for line in lines
    )
    held = [n for n, line in enumerate(lines, 1) if line is None or line[0].strip()]
    ends = [*held, len(lines) + 1]
    assert mg.records_in(path, text) == [
        mg.Record(
            path, n, min(e for e in ends if e >= n), line[1].kind, line[1], line[2]
        )
        for n, line in enumerate(lines, 1)
        if line is not None
    ]


def draw_profile(draw: st.DrawFn) -> Profile:
    """Write a coverage profile over some packages.

    Returns:
        The profile, the import path to directory map, and the ranges
        it should read back as.

    """
    packages = draw(
        st.dictionaries(
            st.from_regex(r"example\.com/m(/[a-z]{1,4}){0,2}", fullmatch=True),
            st.one_of(
                st.just(""), st.from_regex(r"[a-z]{1,4}(/[a-z]{1,4})?", fullmatch=True)
            ),
            min_size=1,
            max_size=3,
        )
    )
    known = sorted(packages)
    lines = ["mode: set"]
    expected: dict[str, list[range]] = {}
    for _ in range(draw(st.integers(0, 8))):
        package = draw(st.sampled_from([*known, "example.com/other"]))
        base = draw(SEGMENT) + ".go"
        start = draw(st.integers(1, 500))
        end = start + draw(st.integers(0, 40))
        count = draw(st.integers(0, 3))
        lines.append(
            f"{package}/{base}:{start}.2,{end}.9 {draw(st.integers(1, 9))} {count}"
        )
        directory = packages.get(package)
        if count and directory is not None:
            path = f"{directory}/{base}" if directory else base
            expected.setdefault(path, []).append(range(start, end + 1))
    return "\n".join(lines) + "\n", packages, expected


profile = st.composite(draw_profile)


# Executed blocks, under the path from the root.
@given(profile())
def test_profile_reads_back(drawn: Profile) -> None:
    """Count-zero and foreign blocks dropped; the rest as ranges."""
    text, packages, expected = drawn
    assert mg.read_coverage(text, packages) == expected


# A path from the root, as the leg spells the root: a resolved Path's.
@given(PATH, st.lists(SEGMENT, min_size=1, max_size=3))
def test_relative_strips_the_root(path: str, root: list[str]) -> None:
    """root/path is path; the root itself is empty."""
    top = "/" + "/".join(root)
    assert mg.relative(f"{top}/{path}", top) == path
    assert not mg.relative(top, top)


def draw_near(draw: st.DrawFn) -> tuple[Placed, list[Placed]]:
    """Draw a mutant, and others that differ from it, some in one field.

    Returns:
        The mutant, and the others.

    """
    placed = draw(PLACED)
    line, name = placed
    near = st.one_of(
        PLACED,
        st.integers(1, 200).map(lambda other: (other, name)),
        KIND.map(lambda other: (line, name._replace(kind=other))),
        COLUMN.map(lambda other: (line, name._replace(column=other))),
        TEXT.map(lambda other: (line, name._replace(original=other))),
        TEXT.map(lambda other: (line, name._replace(written=other))),
    )
    return placed, draw(
        st.lists(near.filter(lambda other: other != placed), max_size=4)
    )


near_mutants = st.composite(draw_near)


# Not covered, explained, or a survivor.
@given(
    st.data(),
    PATH,
    near_mutants(),
    st.sampled_from(["uncovered", "explained", "survived"]),
)
def test_three_classes(
    data: st.DataObject, path: str, drawn: tuple[Placed, list[Placed]], how: str
) -> None:
    """The class follows coverage and a sound record that names the mutant."""
    placed, others = drawn
    recorded = [*others, placed] if how == "explained" else others
    records = data.draw(
        st.permutations([
            mg.Record(path, line, line, name.kind, name, "why")
            for line, name in recorded
        ])
    )
    line, name = placed
    covered = {} if how == "uncovered" else {path: [range(line, line + 1)]}
    shard = mg.Shard("/r", {path}, {path}, covered, records)
    verdict = mg.Verdict()
    mutant = mg.Mutant(
        f"/r/{path}",
        line,
        name.column,
        name.kind,
        text_of(name.original),
        text_of(name.written),
    )
    mg.class_survivor(shard, verdict, mutant, "site")
    assert verdict.not_covered == (["site"] if how == "uncovered" else [])
    assert verdict.survived == (["site"] if how == "survived" else [])
