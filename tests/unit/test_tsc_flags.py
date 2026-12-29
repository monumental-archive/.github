"""Table tests for `belt/tsc_flags.py`: the file's rulings, tsc's booleans.

The pinned compiler against the delivered file is
tests/repo/test_tsc_flags.py's.
"""

from typing import TYPE_CHECKING

from belt import tsc_flags

if TYPE_CHECKING:
    from pathlib import Path

# A `tsc --all` with a boolean to rule in each place the reader must
# look, and every kind of line it must pass over.
HELP = """\
--beforeAnySection
type: boolean

### Command-line Options

--outsideBoolean
type: boolean

### Type Checking

--passedDial
type: boolean
default: false

--argumentDial
type: boolean
default: undefined

--ruledDial, --ruledAlias
type: boolean
default: true

--notABoolean
type: string

--unruledDial
type: boolean
default: false

### Watch and Build Modes

--watchBoolean
type: boolean
"""
RULINGS = """\
# A comment naming --unruledDial is not a ruling.
--passedDial
--argumentDial false
# adjudicated: ruledDial — implied by something
"""


def test_a_flag_and_an_adjudicated_line_are_rulings(tmp_path: Path) -> None:
    """A flag's argument is no ruling, nor is a comment that names a flag."""
    path = tmp_path / "tsc-flags.txt"
    path.write_text(RULINGS)
    assert tsc_flags.ruled(path) == {"--passedDial", "--argumentDial", "--ruledDial"}


def test_the_type_checking_booleans_are_read() -> None:
    """Each by its first name: no other type's, and no other section's."""
    assert tsc_flags.booleans(HELP) == {
        "--passedDial",
        "--argumentDial",
        "--ruledDial",
        "--unruledDial",
    }


def test_the_section_is_the_first_type_checking_heading_s() -> None:
    """From the first `### Type Checking` to the next heading, no further."""
    help_text = (
        "\n### Type Checking\n\n--first\ntype: boolean\n\n"
        "### Type Checking\n\n--second\ntype: boolean\n"
    )
    assert tsc_flags.booleans(help_text) == {"--first"}
