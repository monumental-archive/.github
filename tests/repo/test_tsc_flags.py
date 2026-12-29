"""The pinned tsc's type-checking options, each ruled on by the org (#445, #3676).

Every boolean in the "Type Checking" section of `tsc --all` is passed in
`mise/tsc-flags.txt` or ruled in an `# adjudicated:` line there, so a
strictness option a bump of the compiler adds is red on the bump's own
pull request. Both sides are the canon's, so the comparison is made here
and in no other repository. What is read of each side is
tests/unit/test_tsc_flags.py's.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import tsc_flags
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

FLAGS = repo_support.MISE / "tsc-flags.txt"
REMEDY = "pass it in mise/tsc-flags.txt, or add an '# adjudicated:' line saying why not"


def asked(option: str) -> str:
    """Ask the pinned compiler one question.

    Returns:
        What it printed.

    """
    return subprocess.run(
        ["tsc", option], capture_output=True, text=True, check=True
    ).stdout


def refusal(flags: Path) -> str:
    """Compare the compiler's options with the rulings in `flags`.

    Returns:
        The options not ruled on and the remedy; nothing where all are.

    """
    unruled = sorted(tsc_flags.booleans(asked("--all")) - tsc_flags.ruled(flags))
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
