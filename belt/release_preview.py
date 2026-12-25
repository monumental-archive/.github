"""release:preview: what the next release would be, read-only, not in ci.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). The pinned stele the shared release workflow runs answers
locally: the version decision with its reasoning lines (`stele derive
version`). A repository with no `.github/workflows/release.yml` makes
no release, and is the task's skip.

Usage:
  belt release-preview

Exit 0 on a skip; otherwise stele's own status; 127 for no stele, in
one line (belt/tool_run.py `run`).
"""

import argparse

from belt import stele_derive, tool_run
from belt.skipped import skipped
from belt.tracked import has

# The caller stub a versioned repository tracks.
RELEASE = ".github/workflows/release.yml"


def main(argv: list[str]) -> int:
    """Say the version the next release would take.

    Returns:
        0 on a skip, else stele's status; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt release-preview", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not has(RELEASE):
        return skipped("no release.yml")
    return tool_run.run([
        "stele",
        "derive",
        "version",
        "--git-dir",
        ".",
        *stele_derive.version_args(),
    ])
