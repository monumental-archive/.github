"""The pinned tsc's type-checking options, each ruled on by the org (#445, #3676).

Every boolean in the "Type Checking" section of `tsc --all` is passed in
`mise/tsc-flags.txt` or ruled in an `# adjudicated:` line there, so a
strictness option a bump of the compiler adds is red on the bump's own
pull request. Both sides are the canon's, so the comparison is made here
and in no other repository. The rows over `HELP` and `RULINGS` hold what
is read of each side.
"""

import re
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, typed_std, types_lint
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

FLAGS = repo_support.MISE / "tsc-flags.txt"
REMEDY = "pass it in mise/tsc-flags.txt, or add an '# adjudicated:' line saying why not"
SECTION = "### Type Checking"
ADJUDICATED = re.compile(r"# adjudicated: ([a-zA-Z]*) ")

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


def asked(option: str) -> str:
    """Ask the pinned compiler one question.

    Returns:
        What it printed.

    """
    return subprocess.run(
        ["tsc", option], capture_output=True, text=True, check=True
    ).stdout


def ruled(path: Path) -> set[str]:
    """Read what the org has ruled on.

    Returns:
        Each flag the file passes, and each `--<name>` it adjudicates.

    """
    text = decoded.text_file(path)
    passed = {word for word in types_lint.flag_words(text) if word.startswith("--")}
    names = (typed_std.required(found, 1) for found in ADJUDICATED.finditer(text))
    return passed | {f"--{name}" for name in names}


def booleans(help_text: str) -> set[str]:
    """Pick the type-checking booleans out of `tsc --all`.

    Returns:
        Each `--<name>` in the "Type Checking" section whose type is
        boolean.

    """
    _, _, after = help_text.partition(f"\n{SECTION}\n")
    section, _, _ = after.partition("\n### ")
    # Each option is a block from its `--<name>` line to the next one's.
    return {
        f"--{block.split()[0].removesuffix(',')}"
        for block in section.split("\n--")[1:]
        if "\ntype: boolean" in block
    }


def refusal(flags: Path) -> str:
    """Compare the compiler's options with the rulings in `flags`.

    Returns:
        The options not ruled on and the remedy; nothing where all are.

    """
    unruled = sorted(booleans(asked("--all")) - ruled(flags))
    if not unruled:
        return ""
    head = (
        f"{asked('--version').strip()} has type-checking options the org has not"
        " ruled on:"
    )
    return "\n  ".join([head, *unruled, REMEDY])


def test_every_type_checking_option_is_passed_or_ruled() -> None:
    """The pinned compiler against the delivered file."""
    assert refusal(FLAGS) == ""


@pytest.mark.parametrize(
    ("line", "option"),
    [
        pytest.param("--noImplicitReturns\n", "--noImplicitReturns", id="passed"),
        pytest.param(
            "# adjudicated: strictNullChecks — implied by --strict\n",
            "--strictNullChecks",
            id="adjudicated",
        ),
    ],
)
def test_an_option_taken_out_is_named(line: str, option: str, tmp_path: Path) -> None:
    """A flag no longer passed, and a ruling no longer written."""
    text = FLAGS.read_text()
    assert text.count(line) == 1
    copy = tmp_path / "tsc-flags.txt"
    copy.write_text(text.replace(line, ""))
    version = asked("--version").strip()
    assert refusal(copy) == (
        f"{version} has type-checking options the org has not ruled on:\n"
        f"  {option}\n  {REMEDY}"
    )


def test_a_flag_and_an_adjudicated_line_are_rulings(tmp_path: Path) -> None:
    """A flag's argument is no ruling, nor is a comment that names a flag."""
    path = tmp_path / "tsc-flags.txt"
    path.write_text(RULINGS)
    assert ruled(path) == {"--passedDial", "--argumentDial", "--ruledDial"}


def test_the_type_checking_booleans_are_read() -> None:
    """Each by its first name: no other type's, and no other section's."""
    assert booleans(HELP) == {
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
    assert booleans(help_text) == {"--first"}
