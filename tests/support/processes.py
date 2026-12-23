"""Processes a row needs the fact of, not the work (#2803).

A helper two test modules need lives in tests/support.
"""

import subprocess


def dead_pid() -> int:
    """Start a process and wait for it to end.

    Returns:
        A pid no process holds any more.

    """
    done = subprocess.run(
        ["sh", "-c", "echo $$"], capture_output=True, text=True, check=True
    )
    return int(done.stdout)
