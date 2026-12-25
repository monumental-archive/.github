"""`belt limited` started for real, as a mutation leg starts it (#3164, #3173).

The rows in process are tests/unit/test_limited.py's.
"""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import limited, session
from belt.tree import ROOT
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

CEILING = 256 << 20
# Takes 16 MiB at a time and never lets go. It stops at eight times the
# ceiling, so a ceiling that does not hold is this row's failure and never
# the machine's.
RUNAWAY = f"""
import os
print(os.getpgrp(), flush=True)
held = [bytearray(16 << 20) for _ in range({8 * CEILING // (16 << 20)})]
"""
# The command with a floor of 1 s, so a limit is reached in a second.
QUICK = f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
from belt import limited
limited.FLOOR = 1
sys.exit(limited.main(sys.argv[1:]))
"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Make a mutation run's directory of limits.

    Returns:
        The directory.

    """
    made = tmp_path / "limits"
    made.mkdir()
    return made


def run(command: list[str], folder: Path) -> tuple[int, str]:
    """Start a command in a session, the directory of limits named.

    Returns:
        Its status, and what its session wrote.

    """
    env = repo_support.environment() | {"ORG_LIMITS_DIR": str(folder)}
    return session.in_session(command, env, folder.parent, None)


def test_the_program_is_in_the_session_the_leg_ends(tmp_path: Path) -> None:
    """A child of the leader, in its group, its arguments as typed."""
    shell = ["/bin/sh", "-c", 'echo $PPID; ps -o pgid= -p $$; echo "$1"', "sh", "--"]
    env = repo_support.environment()
    status, said = session.in_session(shell, env, tmp_path, CEILING)
    leader, group, argument = said.split()
    assert (status, group, argument) == (0, leader, "--")


def test_a_clean_run_leaves_a_record_of_its_cpu_time(folder: Path) -> None:
    """The first run that exits 0, in seconds."""
    assert run(limited.under(CEILING, ["/bin/sh", "-c", "exit 0"]), folder) == (0, "")
    (record,) = folder.iterdir()
    assert record.name == "sh.cpu"
    assert 0 < float(record.read_text()) < 5


def test_a_red_run_exits_as_the_program_and_leaves_none(folder: Path) -> None:
    """Its own status through the command, and nothing recorded."""
    assert run(limited.under(CEILING, ["/bin/sh", "-c", "exit 3"]), folder) == (3, "")
    assert list(folder.iterdir()) == []


def test_a_program_that_loops_is_ended_and_named(folder: Path) -> None:
    """Held to a second of CPU time, whatever the clock says."""
    (folder / "sh.cpu").write_text("0\n")
    loop = ["/bin/sh", "-c", "while :; do :; done"]
    quick = [sys.executable, "-I", "-c", QUICK, "--data", str(CEILING)]
    status, said = run([*quick, *loop], folder)
    # Linux kills at the limit; macOS sends the CPU limit's own signal.
    assert (status, said) == (137 if sys.platform == "linux" else 152, "")
    assert (folder / "ended").read_text() == "sh\n"


@pytest.mark.skipif(
    sys.platform != "linux",
    reason="only Linux enforces RLIMIT_DATA; macOS refuses to set it",
)
def test_a_program_that_allocates_without_end_is_ended(folder: Path) -> None:
    """Past the ceiling its allocation fails; nothing is left, and none is named."""
    program = [sys.executable, "-I", "-c", RUNAWAY]
    status, said = run(limited.under(CEILING, program), folder)
    first, *_, last = said.splitlines()
    assert (status, last) == (1, "MemoryError")
    with pytest.raises(ProcessLookupError):
        os.killpg(int(first), 0)
    assert list(folder.iterdir()) == []
