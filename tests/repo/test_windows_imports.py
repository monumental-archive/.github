"""What a Windows test row runs loads where Unix's own modules are absent (#3303).

The canon's gate has no Windows row, so the platform is a child of the
belt's Python with what Windows lacks taken away. The row of the
repository that names the platform is the real one.
"""

import subprocess
import sys

from tests.repo import support as repo_support

WITHOUT = """
import signal, sys
sys.modules["fcntl"] = sys.modules["resource"] = None
for name in ("SIGHUP", "SIGQUIT", "SIGPIPE", "SIGXFSZ"):
    delattr(signal, name)
sys.path.insert(0, sys.argv[1])
import belt.gate_shard, belt.measured, belt.coverage_check
"""


def test_the_commands_a_test_row_runs_load_without_unixs_own() -> None:
    """No fcntl, no resource, and none of the four signals."""
    argv = [sys.executable, "-I", "-c", WITHOUT, str(repo_support.CANON)]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stderr) == (0, "")
