"""A lock's holder is killed: the system frees it (#3303).

The rows in process are tests/unit/test_locked.py's.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, locked
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

HOLDER = """
import pathlib, sys, time
sys.path.insert(0, sys.argv[1])
from belt import locked
with locked.exclusive(pathlib.Path(sys.argv[2])):
    print("held", flush=True)
    time.sleep(600)
"""


def test_a_holder_that_is_killed_leaves_the_lock_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused while the holder lives, taken once it is dead."""
    lock = tmp_path / "lock"
    monkeypatch.setattr(locked, "WAIT", 0)
    argv = [sys.executable, "-I", "-c", HOLDER, str(repo_support.CANON), str(lock)]
    with subprocess.Popen(argv, stdout=subprocess.PIPE) as holder:
        assert holder.stdout is not None
        assert holder.stdout.readline() == b"held\n"
        with (
            pytest.raises(findings.RefusedError, match="database is locked"),
            locked.exclusive(lock),
        ):
            pytest.fail("two hold one lock")
        holder.kill()
        holder.wait()
        with locked.exclusive(lock):
            assert lock.is_file()
