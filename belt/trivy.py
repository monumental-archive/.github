"""lint:trivy: misconfiguration and committed-secret scan of the tracked files.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). trivy walks the directory it is given, so it is given a
scratch copy of the tracked files (belt/tracked_copy.py, #86), removed
when it ends. The scanners are the deterministic two, misconfig and
secret, and no ignore file is read (`--ignorefile ""`). Every
repository has tracked files, so the command never skips.

Usage:
  belt trivy

Exit trivy's own status, 1 for a finding; rsync's, if the copy fails.
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

from belt import tool_run, tracked_copy


def main(argv: list[str]) -> int:
    """Scan a scratch copy of the tracked files.

    Returns:
        trivy's status, or rsync's when the copy fails; argparse's 2 on
        a usage error.

    """
    argparse.ArgumentParser(
        prog="belt trivy", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    with tempfile.TemporaryDirectory() as scratch:
        status = tracked_copy.copied(Path(scratch))
        if status != 0:
            return status
        scanned = subprocess.run([
            "trivy",
            "fs",
            "--scanners",
            "misconfig,secret",
            "--ignorefile",
            "",
            "--exit-code",
            "1",
            scratch,
        ])
        return tool_run.status(scanned.returncode)
