"""lint:gitleaks: a secret scan of the whole history, at commit depth.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). gitleaks reads the history through git (`gitleaks git`),
never a directory's walk, its findings redacted. A tree that is not a
git repository has no history and is the task's skip.

Usage:
  belt gitleaks

Exit 0 on a skip; otherwise gitleaks' own status, its report its own
words; 127 for no gitleaks, in one line (belt/tool_run.py `run`).
"""

import argparse
import subprocess

from belt import tool_run
from belt.skipped import skipped


def main(argv: list[str]) -> int:
    """Scan the repository's history for secrets.

    Returns:
        0 on a skip, else gitleaks' status; argparse's 2 on a usage
        error.

    """
    argparse.ArgumentParser(
        prog="belt gitleaks", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    repository = subprocess.run(
        ["git", "rev-parse", "--git-dir"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if repository.returncode != 0:
        return skipped("not a git repository")
    return tool_run.run(["gitleaks", "git", "--redact", "--no-banner", "."])
