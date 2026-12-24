"""mutants_go.py's readers and survivor classes, on inputs nobody wrote.

The properties of `test_mutants_go.py`'s fixed rows (#1555), over
generated Go files, coverage profiles and gomu results:

- Round trip (T): a `//mutants:equivalent` comment in a file's text
  reads back as its path, line, mutator, column, written text and
  reason, and names its own line as the site when code precedes it, the
  next line when it stands alone; a line without one reads as nothing.
- Round trip (T): a `set`-mode profile's executed blocks read back as
  line ranges under the file's path from the root; a block never
  executed, or in a package outside the shard, is dropped.
- Invariance (V): a path relative to the root and back is the path.
- Invariance (V): a surviving mutant on a covered line with a sound
  record that names it at its site is explained, without one it
  survives, however near another record comes (its line, mutator,
  column or written text alone may differ), and on an uncovered line it
  is not covered, whatever order the records come in.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given
from hypothesis import strategies as st

from belt import mutants_go as mg

# A Go module's file paths: no `:` (module zips refuse one), no spaces.
SEGMENT = st.from_regex(r"[a-z][a-z0-9_.-]{0,6}", fullmatch=True)
PATH = st.lists(SEGMENT, min_size=1, max_size=3).map(lambda p: "/".join(p) + ".go")
KIND = st.from_regex(r"[A-Z][A-Za-z]{2,10}", fullmatch=True)
REASON = st.from_regex(r"[a-z][a-z ,.]{0,30}", fullmatch=True).map(str.strip)
CODE = st.sampled_from(["", "\t", "\tx := a + b ", "\treturn n "])
COLUMN = st.integers(1, 200)
# What a mutant wrote, as a record spells it: one word, `-` for nothing.
WRITTEN = st.sampled_from(["<=", "!=", "-", '""', "<removed>", "0", "true"])
# What tells one mutant of a file from another: line, type, column, text.
NAME = st.tuples(st.integers(1, 200), KIND, COLUMN, WRITTEN)
Name = tuple[int, str, int, str]
Line = tuple[str, str, int, str, str] | None
Profile = tuple[str, dict[str, str], dict[str, list[range]]]


# A record in a file reads back as the comment written.
@given(
    PATH,
    st.lists(
        st.one_of(st.none(), st.tuples(CODE, KIND, COLUMN, WRITTEN, REASON)),
        max_size=8,
    ),
)
def test_records_read_back(path: str, lines: list[Line]) -> None:
    """Every field and its site; a plain line is no record."""
    text = "".join(
        "\tx++\n"
        if line is None
        else f"{line[0]}{mg.MARK} {line[1]} {line[2]} {line[3]} {line[4]}\n"
        for line in lines
    )
    assert mg.records_in(path, text) == [
        mg.Record(path, n, n if line[0].strip() else n + 1, *line[1:])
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


def draw_near(draw: st.DrawFn) -> tuple[Name, list[Name]]:
    """Draw a mutant's name, and others that differ from it, some in one field.

    Returns:
        The name, and the others.

    """
    name = draw(NAME)
    line, kind, column, written = name
    near = st.one_of(
        NAME,
        st.integers(1, 200).map(lambda other: (other, kind, column, written)),
        KIND.map(lambda other: (line, other, column, written)),
        COLUMN.map(lambda other: (line, kind, other, written)),
        WRITTEN.map(lambda other: (line, kind, column, other)),
    )
    return name, draw(st.lists(near.filter(lambda other: other != name), max_size=4))


names = st.composite(draw_near)


# Not covered, explained, or a survivor.
@given(
    st.data(), PATH, names(), st.sampled_from(["uncovered", "explained", "survived"])
)
def test_three_classes(
    data: st.DataObject, path: str, drawn: tuple[Name, list[Name]], how: str
) -> None:
    """The class follows coverage and a sound record that names the mutant."""
    name, others = drawn
    recorded = [*others, name] if how == "explained" else others
    records = data.draw(
        st.permutations([
            mg.Record(path, line, line, kind, column, written, "why")
            for line, kind, column, written in recorded
        ])
    )
    line, kind, column, written = name
    covered = {} if how == "uncovered" else {path: [range(line, line + 1)]}
    shard = mg.Shard("/r", {path}, {path}, covered, records)
    verdict = mg.Verdict()
    mutated = "" if written == "-" else written
    mutant = mg.Mutant(f"/r/{path}", line, column, kind, "was", mutated)
    mg.class_survivor(shard, verdict, mutant, "site")
    assert verdict.not_covered == (["site"] if how == "uncovered" else [])
    assert verdict.survived == (["site"] if how == "survived" else [])
