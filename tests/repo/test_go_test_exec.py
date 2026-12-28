"""go-test-exec started as go's `-exec` starts it (#1651).

That the launched process becomes the binary is read from the launcher
run in a child. The program's rows in process are
tests/unit/test_go_test_exec.py's.
"""

import subprocess
import sys

from tests.repo import support as repo_support
from tests.support import shared as support

# The belt's Python running the belt, as go's `-exec` starts it.
LAUNCHER = [sys.executable, "-I", str(repo_support.CANON), "go-test-exec"]


def test_the_launched_process_is_the_binary() -> None:
    """Exec, not a child: the pid the binary prints is the launcher's."""
    call = subprocess.Popen(
        [*LAUNCHER, "sh", "-c", "echo $$"],
        env=support.environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = call.communicate(timeout=60)
    assert (call.returncode, out) == (0, f"{call.pid}\n"), err
