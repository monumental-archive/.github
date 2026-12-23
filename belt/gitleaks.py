"""lint:gitleaks: a secret scan of the checked-out history, at commit depth.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). gitleaks reads the history through git (`gitleaks git`),
never a directory's walk, its findings redacted. The history is HEAD's
(`--log-opts=HEAD`), every commit it reaches: gitleaks' own default is
every ref the clone holds, so a commit on another fetched branch
reddened every pull request's gate, and the gate is deterministic over
the commit it judges (#2706).

gitleaks exits 0 when git fails under it, having scanned nothing
(measured on 8.30.1), so git is asked for that history first. A git
that cannot walk it is a refusal in git's words, whatever its reason
(#2803), and gitleaks is not started. A branch with no commit yet has
no history, which is no fault: the command says it skipped.

Usage:
  belt gitleaks

Exit 0 on a skip; otherwise gitleaks' own status, its report its own
words; 1 for a history git cannot walk; 127 for no gitleaks, in one line
(belt/tool_run.py `run`).
"""

import argparse
import os
import subprocess

from belt import tool_run, tracked
from belt.skipped import skipped


def main(argv: list[str]) -> int:
    """Scan the repository's history for secrets.

    Returns:
        0 on a skip, else gitleaks' status; argparse's 2 on a usage
        error.

    Raises:
        tracked.GitUnanswerableError: git could not walk HEAD's history.

    """
    argparse.ArgumentParser(
        prog="belt gitleaks", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if tracked.unborn():
        return skipped("no commits")
    walked = subprocess.run(["git", "rev-list", "--count", "HEAD"], capture_output=True)
    if walked.returncode != 0:
        raise tracked.GitUnanswerableError(
            f"git could not walk HEAD's history (exit {walked.returncode}):"
            f" {os.fsdecode(walked.stderr).strip()}"
        )
    return tool_run.run([
        "gitleaks",
        "git",
        "--redact",
        "--no-banner",
        "--log-opts=HEAD",
        ".",
    ])
