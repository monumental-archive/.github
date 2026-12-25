"""`belt limited` started for real, as a mutation leg starts it (#3164, #3173).

The rows in process are tests/unit/test_limited.py's.
"""

import os
import re
import signal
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


def run(command: list[str], cwd: Path) -> tuple[int, str]:
    """Start a command in a session with no ceiling of its own.

    Returns:
        Its status, and what its session wrote.

    """
    return session.in_session(command, repo_support.environment(), cwd, None)


def shell(body: str, limits: Path | None) -> list[str]:
    """Spell a shell started under the ceiling, as a tool starts its tests.

    Returns:
        The command.

    """
    return limited.under(CEILING, ["/bin/sh", "-c", body], limits)


def test_the_program_is_in_the_session_the_leg_ends(tmp_path: Path) -> None:
    """A child of the leader, in its group, its arguments as typed."""
    body = 'echo $PPID; ps -o pgid= -p $$; echo "$1"'
    argv = ["/bin/sh", "-c", body, "sh", "--"]
    env = repo_support.environment()
    status, said = session.in_session(argv, env, tmp_path, CEILING)
    leader, group, argument = said.split()
    assert (status, group, argument) == (0, leader, "--")


def test_a_clean_run_leaves_a_record_of_its_cpu_time(folder: Path) -> None:
    """The first run that exits 0, in seconds."""
    assert run(shell("exit 0", folder), folder) == (0, "")
    (record,) = folder.iterdir()
    assert re.fullmatch(r"sh\.[0-9a-f]{64}\.cpu", record.name)
    assert 0 < float(record.read_text()) < 5


def test_one_name_in_two_directories_is_two_programs(
    folder: Path, tmp_path: Path
) -> None:
    """Two packages' test binaries of one name each keep their own record."""
    assert run(shell("exit 0", folder), tmp_path) == (0, "")
    assert run(shell("exit 0", folder), folder) == (0, "")
    assert len(list(folder.iterdir())) == 2


def test_without_limits_nothing_is_recorded_or_limited(
    folder: Path, tmp_path: Path
) -> None:
    """The tool that starts the tests runs so, twice, with no CPU limit."""
    for _ in range(2):
        assert run(shell("ulimit -t", None), tmp_path) == (0, "unlimited\n")
    assert list(folder.iterdir()) == []
    assert list(tmp_path.iterdir()) == [folder]


def test_a_program_gets_the_default_sigpipe(folder: Path) -> None:
    """A writer whose reader has gone is ended, and does not complain."""
    assert run(shell("yes | head -n 1", None), folder) == (0, "y\n")


def test_a_program_gets_the_default_sigxfsz(folder: Path) -> None:
    """A write past a file-size limit ends the writer, and is not an error."""
    body = "ulimit -f 0; exec head -c 1024 /dev/zero > file"
    assert run(shell(body, None), folder) == (128 + signal.SIGXFSZ, "")


def test_a_red_run_exits_as_the_program_and_leaves_none(folder: Path) -> None:
    """Its own status through the command, and nothing recorded."""
    assert run(shell("exit 3", folder), folder) == (3, "")
    assert list(folder.iterdir()) == []


def test_a_program_that_loops_is_ended_and_named(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Held to a second of CPU time, whatever the clock says."""
    monkeypatch.chdir(folder)
    limited.record(folder, "/bin/sh").write_text("0\n")
    options = ["--data", str(CEILING), "--limits", str(folder)]
    loop = ["/bin/sh", "-c", "while :; do :; done"]
    status, said = run([sys.executable, "-I", "-c", QUICK, *options, *loop], folder)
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
    status, said = run(limited.under(CEILING, program, folder), folder)
    first, *_, last = said.splitlines()
    assert (status, last) == (1, "MemoryError")
    with pytest.raises(ProcessLookupError):
        os.killpg(int(first), 0)
    assert list(folder.iterdir()) == []
