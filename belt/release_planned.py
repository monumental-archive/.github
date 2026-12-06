"""lint:release-planned: a release lands on the commit it was planned at.

The task's comment in mise/config.toml has the reasons (#1472); this is
its logic (#2191). The task file skips a checkout with no HEAD and a
HEAD without a `Planned-At:` trailer, so every commit but a release
commit pays one git read.

HEAD's `Planned-At:` lines must be exactly one, naming a full commit
sha, and that sha must be HEAD^. Otherwise red, counting the commits
between the plan and HEAD^ when the planned commit is in the checkout.
A trailer that is not one sha and a HEAD with no parent are both said
in one run.

Usage:
  belt release-planned               (in the repository)

Exit 0 with one line, 1 with the finding. Stdlib plus git.
"""

import argparse
import re
import shutil
import subprocess

from belt import findings

GIT = shutil.which("git") or "git"
NAME = "lint:release-planned"
TRAILER = "Planned-At:"
PLANNED = re.compile(r"Planned-At: (?P<sha>[0-9a-f]{40})")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run git in the working directory and capture it.

    Returns:
        The run, unchecked: a refusal is an answer here.

    """
    return subprocess.run([GIT, *args], capture_output=True, text=True, check=False)


def between(planned: str, parent: str) -> str:
    """Say how many commits sit between the plan and the release's parent.

    Returns:
        "N commits", "1 commit", or the plan named as not in the
        checkout.

    """
    if git("cat-file", "-e", f"{planned}^{{commit}}").returncode:
        return f"commits ({planned} is not in this checkout)"
    count = int(git("rev-list", "--count", f"{planned}..{parent}").stdout)
    return "1 commit" if count == 1 else f"{count} commits"


def main(argv: list[str]) -> int:
    """Judge HEAD's Planned-At trailer against HEAD^.

    Returns:
        0 when the release lands where it was planned, 1 otherwise.

    """
    argparse.ArgumentParser(
        prog="belt release-planned",
        description="A release commit lands on the commit it was planned at",
    ).parse_args(argv)
    message = git("log", "-1", "--format=%B", "HEAD").stdout
    trailers = [line for line in message.split("\n") if line.startswith(TRAILER)]
    matched = PLANNED.fullmatch(trailers[0]) if len(trailers) == 1 else None
    if matched is None:
        findings.finding(
            "", "HEAD's Planned-At trailer is not one full commit sha:", trailers
        )
    parent = git("rev-parse", "--verify", "-q", "HEAD^").stdout.strip()
    if not parent:
        plan = f"; it was planned at {matched['sha']}" if matched else ""
        findings.finding("", f"HEAD has no parent in this checkout{plan}")
    if matched is None or not parent:
        return 1
    planned = matched["sha"]
    if parent == planned:
        print(f"{NAME}: the release lands on {planned}, where it was planned")
        return 0
    findings.finding(
        "",
        f"the release was planned at {planned} but lands on {parent}:",
        [
            f"{between(planned, parent)} would ship without release notes;",
            "the Release PR is regenerated on the next push (#1472)",
        ],
    )
    return 1
