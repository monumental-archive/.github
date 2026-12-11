"""lint:version-mirrors: every version mirror carries the released version.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). stele derives the bump the history asks for and checks each
mirror against it (`stele derive bump --check`). A repository with no
`.github/workflows/release.yml` is not a versioned one, and is the
task's skip; a belt with no stele is refused by name.

Usage:
  belt version-mirrors

Exit 0 on a skip; 1 when stele is not on PATH; otherwise stele's own
status, its report its own words.
"""

import argparse
import shutil
import subprocess

from belt import findings, tool_run
from belt.skipped import skipped
from belt.tracked import has

# The caller stub a versioned repository tracks.
RELEASE = ".github/workflows/release.yml"


def main(argv: list[str]) -> int:
    """Check the version mirrors against stele's derived bump.

    Returns:
        0 on a skip, else stele's status; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: stele is not on PATH.

    """
    argparse.ArgumentParser(
        prog="belt version-mirrors", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not has(RELEASE):
        return skipped("no release.yml, not a versioned repo")
    if shutil.which("stele") is None:
        raise findings.RefusedError("stele missing from the belt")
    checked = subprocess.run(["stele", "derive", "bump", "--git-dir", ".", "--check"])
    return tool_run.status(checked.returncode)
