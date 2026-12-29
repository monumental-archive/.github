"""mutants_go.py's readers and survivor classes, on inputs nobody wrote.

The properties of `test_mutants_go.py`'s fixed rows (#1555), over
generated Go files and gomu results:

- Round trip (T): a comment that records a mutant, of either mark, in a
  file's text reads back as its path, line, mark, mutator, column,
  original, written text and reason, and names its own line as the site
  when code precedes it, the first line below that is not a record alone
  when it stands alone; a line without one reads as nothing. Every
  character a comment can hold is one of its line (#3566).
- Round trip (T): the word that spells a mutant's text holds no
  whitespace and decodes back to the text, for any text, so no two
  texts share one.
- Invariance (V): a path relative to the root and back is the path.
- Invariance (V): a mutant no test noticed is explained by a sound record
  that names it at its site, under `unreachable` where gomu reports it
  NOT_COVERED and under `equivalent` where it reports it SURVIVED; without
  one it is red as what gomu reported, however near another record comes
  (its line, mark, mutator, column, original or written text alone may
  differ), whatever order the records come in.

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
# What a comment can hold: any character but the newline that ends it,
# those another tool ends a line at drawn often (#3566).
COMMENT = st.text(
    st.one_of(
        st.sampled_from("ab \r\v\f\x1c\x1d\x1e\x85\u2028\u2029"),
        st.characters(codec="utf-8", exclude_characters="\n"),
    ),
    max_size=12,
)
REASON = COMMENT.map(lambda said: f"a{said}".rstrip())
CODE = st.sampled_from(["", "\t", "\tx := a + b ", "\treturn n "])
COLUMN = st.integers(1, 200)
# A mutant's text, as a record spells it.
TEXT = st.one_of(
    st.sampled_from(["<=", "!=", "-", "", '"a b"', '"ab"', r"\0"]), st.text(max_size=4)
).map(mg.word)
NAME = st.builds(mg.Name, KIND, COLUMN, TEXT, TEXT)
MARK = st.sampled_from(mg.Mark)
# What a record says: its site's line, its mark, and its mutant's name there.
PLACED = st.tuples(st.integers(1, 200), MARK, NAME)
Placed = tuple[int, mg.Mark, mg.Name]
# A record after its code, or the comment of a line that holds none.
Line = tuple[str, mg.Mark, mg.Name, str] | str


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
        st.one_of(COMMENT, st.tuples(CODE, MARK, NAME, REASON)),
        max_size=8,
    ),
)
def test_records_read_back(path: str, lines: list[Line]) -> None:
    """Every field and its site; a plain line is no record."""
    text = "".join(
        f"\tx++ // {line}\n"
        if isinstance(line, str)
        else f"{line[0]}{line[1]} {line[2].spelled} {line[3]}\n"
        for line in lines
    )
    held = [
        n for n, line in enumerate(lines, 1) if isinstance(line, str) or line[0].strip()
    ]
    ends = [*held, len(lines) + 1]
    assert mg.records_in(path, text) == [
        mg.Record(
            path,
            n,
            min(e for e in ends if e >= n),
            line[1],
            line[2].kind,
            line[2],
            line[3],
        )
        for n, line in enumerate(lines, 1)
        if not isinstance(line, str)
    ]


# A path from the root, as the leg spells the root: a resolved Path's.
@given(PATH, st.lists(SEGMENT, min_size=1, max_size=3))
def test_relative_strips_the_root(path: str, root: list[str]) -> None:
    """root/path is path; the root itself is empty."""
    top = "/" + "/".join(root)
    assert mg.relative(f"{top}/{path}", top) == path
    assert not mg.relative(top, top)


def draw_near(draw: st.DrawFn) -> tuple[Placed, list[Placed]]:
    """Draw the record that explains a mutant, and others that do not.

    Returns:
        The record, and the others, some of which differ in one field.

    """
    placed = draw(PLACED)
    line, mark, name = placed
    near = st.one_of(
        PLACED,
        st.integers(1, 200).map(lambda other: (other, mark, name)),
        MARK.map(lambda other: (line, other, name)),
        KIND.map(lambda other: (line, mark, name._replace(kind=other))),
        COLUMN.map(lambda other: (line, mark, name._replace(column=other))),
        TEXT.map(lambda other: (line, mark, name._replace(original=other))),
        TEXT.map(lambda other: (line, mark, name._replace(written=other))),
    )
    return placed, draw(
        st.lists(near.filter(lambda other: other != placed), max_size=4)
    )


near_records = st.composite(draw_near)


# Explained, or a survivor or not covered as gomu reports it.
@given(st.data(), PATH, near_records(), st.sampled_from(["explained", "red"]))
def test_three_classes(
    data: st.DataObject,
    path: str,
    drawn: tuple[Placed, list[Placed]],
    how: str,
) -> None:
    """The class follows gomu's status and a sound record under its mark."""
    placed, others = drawn
    records = data.draw(
        st.permutations([
            mg.Record(path, line, line, mark, name.kind, name, "why")
            for line, mark, name in (
                [*others, placed] if how == "explained" else others
            )
        ])
    )
    line, mark, name = placed
    unrun = mark is mg.Mark.UNREACHABLE
    mutant = mg.Mutant(
        path,
        line,
        name.column,
        name.kind,
        text_of(name.original),
        text_of(name.written),
        1,
        2,
    )
    status = "NOT_COVERED" if unrun else "SURVIVED"
    verdict = mg.classify([mg.Result(mutant, status, "", "")])
    mg.explain(mg.sound(records, {path}), verdict, None)
    red = [mutant.spelled] if how == "red" else []
    assert (verdict.survived, verdict.not_covered) == (
        ([], red) if unrun else (red, [])
    )
