"""tsc_flags.py's two readers, on help and rulings nobody wrote down.

The properties of `test_tsc_flags.py`'s fixed rows (#3665), over
generated `tsc --all` text and rulings files:

- Round trip (T): of options written as tsc prints them, in any section
  and with any type, `booleans` gives exactly the type-checking ones
  whose type is boolean, by their first name.
- Round trip (T): `ruled` gives exactly the flags a rulings file passes
  and the names it adjudicates, whatever prose stands between them.
- Refusal (R): any text is read, and never ends in a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import given
from hypothesis import strategies as st

from belt import tsc_flags

NAME = st.from_regex(r"[a-z][a-zA-Z]{0,12}", fullmatch=True)
# A line of an option's own words: nothing that opens an option or a section.
PROSE = st.from_regex(r"[A-Za-z][A-Za-z ,.]{0,20}", fullmatch=True)
BEFORE = "Command-line Options"
CHECKED = "Type Checking"
AFTER = "Watch and Build Modes"


class Option(NamedTuple):
    """One option as `tsc --all` prints it."""

    name: str
    alias: str | None
    prose: str
    kind: str

    def text(self) -> str:
        """Print it as tsc does.

        Returns:
            Its block, a blank line last.

        """
        alias = f", --{self.alias}" if self.alias else ""
        return (
            f"--{self.name}{alias}\n{self.prose}\ntype: {self.kind}\ndefault: false\n\n"
        )


OPTIONS = st.lists(
    st.builds(
        Option,
        NAME,
        st.none() | NAME,
        PROSE,
        st.sampled_from(["boolean", "string", "number", "boolean or string"]),
    ),
    max_size=5,
)


@given(OPTIONS, OPTIONS, OPTIONS, st.booleans())
def test_the_type_checking_booleans_are_read(
    before: list[Option], checked: list[Option], after: list[Option], last: bool
) -> None:
    """Only that section's, whether or not another follows it."""
    sections = [(BEFORE, before), (CHECKED, checked)]
    if not last:
        sections.append((AFTER, after))
    text = "tsc: The TypeScript Compiler\n\n" + "".join(
        f"### {head}\n\n{''.join(option.text() for option in options)}"
        for head, options in sections
    )
    want = {f"--{o.name}" for o in checked if o.kind.startswith("boolean")}
    assert tsc_flags.booleans(text) == want


@given(st.text())
def test_any_help_is_read(text: str) -> None:
    """Every name found is a flag's; no text ends in a traceback."""
    found = tsc_flags.booleans(f"\n{tsc_flags.SECTION}\n{text}")
    assert all(name.startswith("--") for name in found)


@given(
    st.lists(
        st.one_of(
            st.tuples(st.just("passed"), NAME),
            st.tuples(st.just("adjudicated"), NAME),
            st.tuples(st.just("prose"), NAME),
        )
    ),
    st.sampled_from(["", " false", "  # why"]),
)
def test_what_a_file_rules_is_read(lines: list[tuple[str, str]], tail: str) -> None:
    """A flag passed, or adjudicated; one a comment names is neither."""
    spelled = {
        "passed": "--{}" + tail,
        "adjudicated": "# adjudicated: {} — implied",
        "prose": "# not --{} here",
    }
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "tsc-flags.txt"
        path.write_text("".join(f"{spelled[k].format(n)}\n" for k, n in lines))
        found = tsc_flags.ruled(path)
    assert found == {f"--{name}" for kind, name in lines if kind != "prose"}
