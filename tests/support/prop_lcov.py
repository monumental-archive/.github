"""The one generator of lcov tracefiles the property files draw from (#3662).

`TRACEFILES` draws a report as its writers write one, with what it says
beside its text. A writer names a file once, in either platform's
spelling, repeats a line or a branch, adds a checksum, and puts records
between them that no reader here takes: a test's name and functions. A
count is one whose sums a float holds exactly, as the belt's reader takes
them.

`JUNK` draws a line that opens as a record and holds anything but a
carriage return, which the belt's readers of a file take for a line's end.

What `TRACEFILES` promises, held here: its text states each file's lines
found and hit as its records do, so a reader of the totals and a reader
of the records are given one report.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from dataclasses import dataclass

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded

COUNT = st.one_of(st.just(0), st.integers(0, 3), st.integers(0, 2**40))
# A path from the workspace's root, as each platform writes one.
SOURCE = st.sampled_from(["a.ts", "src/a.ts", "src\\a.ts", "src/b:c.rs", "é/x.rs"])
LINES = st.lists(st.tuples(st.integers(1, 30), COUNT), max_size=6)
BRANCHES = st.lists(
    st.tuples(
        st.integers(1, 30),
        st.sampled_from(["0", "1", "e0"]),
        st.sampled_from(["0", "1", "10"]),
        st.one_of(st.none(), COUNT),
    ),
    max_size=6,
)
PASSED_OVER = st.sampled_from(["TN:", "FN:1,f", "FNDA:3,f", "FNF:1", "VER:9", ""])
OUTSIDE = st.sampled_from(["DA:7,9", "DA:x", "BRDA:1", "TN:t", "end_of_record", ""])
JUNK = st.builds(
    "{}{}".format,
    st.sampled_from(["DA:", "BRDA:", "SF:", "LF:", "LH:", "end_of_record", ""]),
    st.one_of(
        st.text(
            st.characters(exclude_characters="\r", exclude_categories=["Cs"]),
            max_size=8,
        ),
        st.lists(
            st.sampled_from(["1", "0", "-", "-1", "x", "", "nan", "inf", "1e999"]),
            max_size=5,
        ).map(",".join),
    ),
)


@dataclass(frozen=True)
class Tracefile:
    """A report's text, and the hits it states by file."""

    text: str
    lines: dict[str, dict[int, int]]
    branches: dict[str, dict[tuple[int, str, str], int]]

    @property
    def found(self) -> int:
        """Count the lines found."""
        return sum(len(lines) for lines in self.lines.values())

    @property
    def hit(self) -> int:
        """Count the lines hit."""
        return sum(1 for lines in self.lines.values() for n in lines.values() if n)

    @property
    def percent(self) -> str:
        """Spell the lines hit of those found as a leg line does, "" for none."""
        return f"{self.hit * 100 / self.found:.16g}" if self.found else ""


@st.composite
def tracefile(draw: st.DrawFn) -> Tracefile:
    """Draw one report.

    Returns:
        The report.

    """
    text: list[str] = []
    lines: dict[str, dict[int, int]] = {}
    branches: dict[str, dict[tuple[int, str, str], int]] = {}
    for source in draw(st.lists(SOURCE, max_size=4, unique_by=named)):
        mine: dict[int, int] = {}
        taken: dict[tuple[int, str, str], int] = {}
        lines[named(source)], branches[named(source)] = mine, taken
        text += [draw(OUTSIDE), f"SF:{source}", draw(PASSED_OVER)]
        for line, count in draw(LINES):
            mine[line] = mine.get(line, 0) + count
            text.append(f"DA:{line},{count}{draw(st.sampled_from(['', ',0f3c']))}")
        for line, block, branch, hits in draw(BRANCHES):
            key = (line, block, branch)
            taken[key] = taken.get(key, 0) + (hits or 0)
            text.append(f"BRDA:{line},{block},{branch},{'-' if hits is None else hits}")
        text += [
            f"LF:{len(mine)}",
            f"LH:{sum(1 for n in mine.values() if n)}",
            "end_of_record",
        ]
    return Tracefile("".join(f"{line}\n" for line in text), lines, branches)


def named(source: str) -> str:
    """Name a file as every platform's report means it.

    Returns:
        Its path with `/`.

    """
    return source.replace("\\", "/")


TRACEFILES = tracefile()


@given(TRACEFILES)
def test_the_totals_are_the_records(report: Tracefile) -> None:
    """LF and LH, summed over the text, are the lines found and hit."""
    stated = [line.partition(":") for line in decoded.lines(report.text)]
    totals = {
        name: sum(int(value) for record, _, value in stated if record == name)
        for name in ("LF", "LH")
    }
    assert totals == {"LF": report.found, "LH": report.hit}
