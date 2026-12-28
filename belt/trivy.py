"""lint:trivy: misconfiguration and committed-secret scan of the tracked files.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). The scan is judged by the tracked files and the trivy the belt
pins, and by nothing else (#3509). trivy walks the directory it is
given, so it is given a scratch copy of the tracked files
(belt/tracked_copy.py, #86). Its cache is a scratch directory of its
own, empty, so it judges by the checks embedded in its binary, never by
a bundle it downloads or one the machine holds. Its module directory is
another, so none of the machine's modules is loaded. All three are
removed when it ends. The scanners are the deterministic two, misconfig
and secret; none of the repository's `.trivyignore`, `trivy.yaml` and
`trivy-secret.yaml` is read, and nothing is sent to trivy's vendor.
Every repository has tracked files, so the command never skips.

Usage:
  belt trivy

Exit trivy's own status, 1 for a finding; rsync's, if the copy fails;
127 for no trivy, in one line (belt/tool_run.py `run`).
"""

import argparse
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
    with (
        tempfile.TemporaryDirectory() as cache,
        tempfile.TemporaryDirectory() as modules,
        tempfile.TemporaryDirectory() as scratch,
    ):
        status = tracked_copy.copied(Path(scratch))
        if status != 0:
            return status
        return tool_run.run([
            "trivy",
            "fs",
            "--scanners",
            "misconfig,secret",
            "--ignorefile",
            "",
            "--config",
            "",
            "--secret-config",
            "",
            "--skip-check-update",
            "--skip-version-check",
            "--disable-telemetry",
            "--exit-code",
            "1",
            "--cache-dir",
            cache,
            "--module-dir",
            modules,
            scratch,
        ])
