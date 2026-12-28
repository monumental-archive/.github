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

from belt import launcher, tsc_flags
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

TASK = "lint:tsc-flags"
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


# The stand-in tsc prints `HELP` for `--all` and a version for the other
# question, and exits 1 on the question STUB_FAILS names.
TSC = f"""\
#!{sys.executable}
import os, sys
if sys.argv[1] == os.environ.get("STUB_FAILS"):
    sys.exit(1)
print({HELP!r} if sys.argv[1] == "--all" else "Version 9.9.9")
"""


@pytest.fixture
def stand_in(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Callable[[str], None]:
    """Put the stand-in tsc on PATH, and nothing else.

    Returns:
        A function that writes the rulings file as the module's MISE's.

    """
    as_task(TASK)
    tsc = store.plant(tmp_path / "stubs" / "tsc", TSC)
    monkeypatch.setenv("PATH", str(tsc.parent))

    def written(text: str) -> None:
        (tmp_path / "tsc-flags.txt").write_text(text)
        monkeypatch.setattr(tsc_flags, "MISE", tmp_path)

    return written


def test_tsc_missing_is_a_finding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Named before the rulings are read."""
    as_task(TASK)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    status = launcher.ended(lambda: tsc_flags.main([]))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: tsc missing from the belt\n  {support.lacks(TASK, 'typescript')}\n",
    )


def test_an_unruled_option_is_named(
    stand_in: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Only a type-checking boolean neither passed nor adjudicated."""
    stand_in(RULINGS)
    status = tsc_flags.main([])
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: Version 9.9.9 has type-checking options the org has not ruled"
        " on:\n  --unruledDial\n" + REMEDY,
    )


def test_unruled_options_are_named_in_order(
    stand_in: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """An empty rulings file leaves every type-checking boolean, sorted."""
    stand_in("")
    status = tsc_flags.main([])
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: Version 9.9.9 has type-checking options the org has not ruled"
        " on:\n  --argumentDial\n  --passedDial\n  --ruledDial\n  --unruledDial\n"
        + REMEDY,
    )


def test_every_option_ruled_passes(
    stand_in: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """A flag with an argument is passed; an adjudicated line is ruled."""
    stand_in(RULINGS + "--unruledDial\n")
    status = tsc_flags.main([])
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
    status = tsc_flags.main([])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert re.fullmatch(
        rf"{TASK}: every type-checking option of Version \S+ is passed or ruled\n",
        out,
    )


@pytest.mark.parametrize("failing", ["--version", "--all"])
def test_a_tsc_that_fails_ends_the_run(
    failing: str,
    stand_in: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tsc exiting 1 on either question: its error, never a verdict on nothing."""
    stand_in(RULINGS)
    monkeypatch.setenv("STUB_FAILS", failing)
    with pytest.raises(subprocess.CalledProcessError) as ended:
        tsc_flags.main([])
    argv = ["tsc", failing]
    assert str(ended.value) == f"Command {argv!r} returned non-zero exit status 1."


def test_a_flags_file_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """--flags: argparse's exit 2, usage and error; the file is the belt's (#2681)."""
    with pytest.raises(SystemExit) as ended:
        tsc_flags.main(["--flags", "x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt tsc-flags [-h]",
        "belt tsc-flags: error: unrecognized arguments: --flags x",
    ]
