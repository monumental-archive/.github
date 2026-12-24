"""mutants_go.py's readers and survivor classes, on inputs nobody wrote.

The properties of `test_mutants_go.py`'s fixed rows (#1555), over
generated Go files, coverage profiles and gomu results:

- Round trip (T): a comment that records a mutant, of either mark, in a
  file's text reads back as its path, line, mark, mutator, column,
  original, written text and reason, and names its own line as the site
  when code precedes it, the first line below that is not a record alone
  when it stands alone; a line without one reads as nothing.
- Round trip (T): the word that spells a mutant's text holds no
  whitespace and decodes back to the text, for any text, so no two
  texts share one.
- Round trip (T): a `set`-mode profile's blocks read back as their
  first and last places, each with whether it ran, under the file's path
  from the root; a block in a package outside the shard is dropped.
- Invariance (V): a path relative to the root and back is the path.
- Invariance (V): the profile says a line did not run where blocks hold
  it and none of them ran, and not where any of them ran or where none
  holds it, whatever other blocks the file has and in whatever order.
- Invariance (V): a surviving mutant with a sound record that names it
  at its site is explained, under `unreachable` where its line's block
  did not run and under `equivalent` where it ran or the profile is
  silent; without one it is not covered on the first line and survives
  on the others, however near another record comes (its line, mark,
  mutator, column, original or written text alone may differ), whatever
  order the records come in.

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
MARK = st.sampled_from(mg.Mark)
# What a record says: its site's line, its mark, and its mutant's name there.
PLACED = st.tuples(st.integers(1, 200), MARK, NAME)
Placed = tuple[int, mg.Mark, mg.Name]
Line = tuple[str, mg.Mark, mg.Name, str] | None
Profile = tuple[str, dict[str, str], dict[str, list[mg.Block]]]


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
        st.one_of(st.none(), st.tuples(CODE, MARK, NAME, REASON)),
        max_size=8,
    ),
)
def test_records_read_back(path: str, lines: list[Line]) -> None:
    """Every field and its site; a plain line is no record."""
    text = "".join(
        "\tx++\n"
        if line is None
        else f"{line[0]}{line[1]} {line[2].spelled} {line[3]}\n"
        for line in lines
    )
    held = [n for n, line in enumerate(lines, 1) if line is None or line[0].strip()]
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
        if line is not None
    ]


def lines_of(lines: range, *, ran: bool) -> mg.Block:
    """Make a block that holds some whole lines.

    Returns:
        The block, from its first line's first column.

    """
    return mg.Block(mg.Place(lines.start, 1), mg.Place(lines.stop - 1, 99), ran)


def draw_profile(draw: st.DrawFn) -> Profile:
    """Write a coverage profile over some packages.

    Returns:
        The profile, the import path to directory map, and the blocks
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
    expected: dict[str, list[mg.Block]] = {}
    for _ in range(draw(st.integers(0, 8))):
        package = draw(st.sampled_from([*known, "example.com/other"]))
        base = draw(SEGMENT) + ".go"
        start = draw(st.integers(1, 500))
        end = start + draw(st.integers(0, 40))
        first, last = draw(COLUMN), draw(COLUMN)
        count = draw(st.integers(0, 3))
        lines.append(
            f"{package}/{base}:{start}.{first},{end}.{last}"
            f" {draw(st.integers(1, 9))} {count}"
        )
        directory = packages.get(package)
        if directory is not None:
            path = f"{directory}/{base}" if directory else base
            expected.setdefault(path, []).append(
                mg.Block(mg.Place(start, first), mg.Place(end, last), count > 0)
            )
    return "\n".join(lines) + "\n", packages, expected


profile = st.composite(draw_profile)


# Every block, under the path from the root.
@given(profile())
def test_profile_reads_back(drawn: Profile) -> None:
    """Foreign blocks dropped; the rest with their places, run or not."""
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


# What the blocks that hold a line say, among others that do not.
@given(st.data(), st.integers(1, 200), st.lists(st.booleans(), max_size=4))
def test_a_line_is_read_from_the_blocks_that_hold_it(
    data: st.DataObject, line: int, holding: list[bool]
) -> None:
    """Not run: held, and by no block that ran. Silence does not say so."""
    below = st.builds(lines_of, st.just(range(line)), ran=st.booleans())
    above = st.builds(lines_of, st.just(range(line + 1, line + 9)), ran=st.booleans())
    others = data.draw(st.lists(st.one_of(below, above), max_size=4))
    held = [lines_of(range(line, line + 1), ran=ran) for ran in holding]
    blocks = data.draw(st.permutations([*held, *others]))
    assert mg.not_run(blocks, line) is (bool(holding) and True not in holding)


# Explained, or a survivor or not covered by what the profile says of the line.
@given(st.data(), PATH, near_records(), st.sampled_from(["explained", "red"]))
def test_three_classes(
    data: st.DataObject,
    path: str,
    drawn: tuple[Placed, list[Placed]],
    how: str,
) -> None:
    """The class follows coverage and a sound record under the mark it takes."""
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
    # The line below is in a block that ran, whatever this one is in.
    blocks = [lines_of(range(line + 1, line + 2), ran=True)]
    if unrun or data.draw(st.booleans()):
        blocks.append(lines_of(range(line, line + 1), ran=not unrun))
    shard = mg.Shard("/r", {path}, {path}, {path: blocks}, records)
    verdict = mg.Verdict()
    mutant = mg.Mutant(
        f"/r/{path}",
        line,
        name.column,
        name.kind,
        text_of(name.original),
        text_of(name.written),
    )
    verdict.survivors.append(mg.survivor(shard, path, mutant))
    mg.explain(shard, verdict)
    red = [f"{path}:{mutant.spelled}"] if how == "red" else []
    assert (verdict.survived, verdict.not_covered) == (
        ([], red) if unrun else (red, [])
    )
