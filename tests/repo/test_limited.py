"""`belt limited` started for real, as the Go mutation leg starts it (#3164).

The rows in process are tests/unit/test_limited.py's.
"""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import mutants_go
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

CEILING = 256 << 20
# Takes 16 MiB at a time and never lets go. It stops at eight times the
# ceiling, so a ceiling that does not hold is this row's failure and never
# the machine's.
RUNAWAY = f"""
import os
print(os.getpid(), flush=True)
held = [bytearray(16 << 20) for _ in range({8 * CEILING // (16 << 20)})]
"""


def test_the_started_process_is_the_program(tmp_path: Path) -> None:
    """Exec, not a child: the program leads the session the leg ends."""
    shell = ["/bin/sh", "-c", 'echo $$; ps -o pgid= -p $$; echo "$1"', "sh", "--"]
    env = repo_support.environment()
    status, said = mutants_go.in_session(shell, env, tmp_path, CEILING)
    pid, session, argument = said.split()
    assert (status, session, argument) == (0, pid, "--")


@pytest.mark.skipif(
    sys.platform != "linux",
    reason="only Linux enforces RLIMIT_DATA; macOS refuses to set it",
)
def test_a_program_that_allocates_without_end_is_ended(tmp_path: Path) -> None:
    """Past the ceiling its allocation fails, and nothing of it is left."""
    program = [sys.executable, "-I", "-c", RUNAWAY]
    env = repo_support.environment()
    status, said = mutants_go.in_session(program, env, tmp_path, CEILING)
    first, *_, last = said.splitlines()
    assert (status, last) == (1, "MemoryError")
    with pytest.raises(ProcessLookupError):
        os.killpg(int(first), 0)
