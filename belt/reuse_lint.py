"""lint:reuse: the tracked files comply with the REUSE specification.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). reuse walks the directory it is given, so it is given a
scratch copy of the tracked files (belt/tracked_copy.py, #86), removed
when it ends. No tracked REUSE.toml is the task's skip.

Usage:
  belt reuse-lint

Exit 0 on a skip; otherwise reuse's own status, its report its own
words; rsync's, if the copy fails.
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

from belt import tool_run, tracked_copy
from belt.skipped import skipped
from belt.tracked import has


def main(argv: list[str]) -> int:
    """Lint a scratch copy of the tracked files against the REUSE spec.

    Returns:
        0 on a skip, else reuse's status, or rsync's when the copy
        fails; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt reuse-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not has("REUSE.toml"):
        return skipped("no tracked REUSE.toml")
    with tempfile.TemporaryDirectory() as scratch:
        status = tracked_copy.copied(Path(scratch))
        if status != 0:
            return status
        linted = subprocess.run(["reuse", "--root", scratch, "lint"])
        return tool_run.status(linted.returncode)
