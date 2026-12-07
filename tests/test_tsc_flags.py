"""Table tests for `lint:tsc-flags`' command, `belt tsc-flags` (#445, #2191).

Each row calls `main` in this process and asserts the status and every
line said: tsc missing, an unruled option named, the stand-in's every
option ruled, and the belt's own tsc held against the delivered
`mise/tsc-flags.txt`, which is the gate's own check.
"""

import re
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import tsc_flags
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:tsc-flags"
FLAGS = support.MISE / "tsc-flags.txt"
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
REMEDY = (
    "  pass it in mise/tsc-flags.txt, or add an '# adjudicated:' line saying why not\n"
)


@fixture
def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Callable[[str], Path]:
    """Put a stand-in tsc on PATH that prints `HELP` for `--all`.

    Returns:
        A function that writes the rulings file and returns its path.

    """
    as_task(TASK)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "tsc").write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"print({HELP!r} if sys.argv[1] == '--all' else 'Version 9.9.9')\n",
    )
    (stubs / "tsc").chmod(0o755)
    monkeypatch.setenv("PATH", str(stubs))

    def written(text: str) -> Path:
        path = tmp_path / "tsc-flags.txt"
        path.write_text(text)
        return path

    return written


def test_tsc_missing_is_a_finding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Named before the rulings are read."""
    as_task(TASK)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    status = tsc_flags.main(["--flags", str(tmp_path / "absent.txt")])
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: tsc missing from the belt\n",
    )


def test_an_unruled_option_is_named(
    stand_in: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """Only a type-checking boolean neither passed nor adjudicated."""
    status = tsc_flags.main(["--flags", str(stand_in(RULINGS))])
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: Version 9.9.9 has type-checking options the org has not ruled"
        " on:\n  --unruledDial\n" + REMEDY,
    )


def test_unruled_options_are_named_in_order(
    stand_in: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """An empty rulings file leaves every type-checking boolean, sorted."""
    status = tsc_flags.main(["--flags", str(stand_in(""))])
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: Version 9.9.9 has type-checking options the org has not ruled"
        " on:\n  --argumentDial\n  --passedDial\n  --ruledDial\n  --unruledDial\n"
        + REMEDY,
    )


def test_every_option_ruled_passes(
    stand_in: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """A flag with an argument is passed; an adjudicated line is ruled."""
    path = stand_in(RULINGS + "--unruledDial\n")
    status = tsc_flags.main(["--flags", str(path)])
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: every type-checking option of Version 9.9.9 is passed or ruled\n",
        "",
    )


def test_the_section_is_the_first_type_checking_heading_s() -> None:
    """From the first `### Type Checking` to the next heading, no further."""
    help_text = (
        "\n### Type Checking\n\n--first\ntype: boolean\n\n"
        "### Type Checking\n\n--second\ntype: boolean\n"
    )
    assert tsc_flags.booleans(help_text) == {"--first"}


def test_the_belt_tsc_is_ruled_by_the_delivered_file(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The gate's own check: the pinned compiler against the org's file."""
    as_task(TASK)
    status = tsc_flags.main(["--flags", str(FLAGS)])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert re.fullmatch(
        rf"{TASK}: every type-checking option of Version \S+ is passed or ruled\n",
        out,
    )


@pytest.mark.parametrize("failing", ["--version", "--all"])
def test_a_tsc_that_fails_ends_the_run(
    failing: str,
    stand_in: Callable[[str], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tsc exiting 1 on either question: its error, never a verdict on nothing."""
    flags = stand_in(RULINGS)
    stubs = tmp_path / "failing"
    stubs.mkdir()
    (stubs / "tsc").write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.exit(1 if sys.argv[1] == {failing!r} else 0)\n",
    )
    (stubs / "tsc").chmod(0o755)
    monkeypatch.setenv("PATH", str(stubs))
    with pytest.raises(subprocess.CalledProcessError) as ended:
        tsc_flags.main(["--flags", str(flags)])
    argv = ["tsc", failing]
    assert str(ended.value) == f"Command {argv!r} returned non-zero exit status 1."


def test_no_flags_file_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """No --flags: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        tsc_flags.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt tsc-flags: error: the following arguments are required: --flags"
    )


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line and what the command holds."""
    with pytest.raises(SystemExit) as ended:
        tsc_flags.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt tsc-flags [-h] --flags FLAGS",
        "",
        "every type-checking option of the pinned tsc is ruled",
    ]
