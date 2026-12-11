"""lint:release-planned: a release lands on the commit it was planned at.

The task's comment in mise/config.toml has the reasons (#1472); this is
its logic (#2191). A release commit is one whose message carries a
`Planned-At:` trailer, and this module is the one place that reads it:
the lint, and the gate's plan job asking whether a merge group's head
is a release commit (#2727).

HEAD's `Planned-At:` lines must be exactly one, naming a full commit
sha, and that sha must be HEAD^. Otherwise red, counting the commits
between the plan and HEAD^ when the planned commit is in the checkout.
A trailer that is not one sha and a HEAD with no parent are both said
in one run, a group of two refusals (#2706). A checkout with no HEAD,
and a HEAD with no trailer, skip clean by name.

Usage:
  belt release-planned               (in the repository)
  belt release-planned planned       (release=true|false, for GITHUB_OUTPUT)

Exit 0 with one line, 1 with the finding, raised as
`findings.RefusedError` for the launcher to write. Stdlib plus git.
"""

import argparse
import re
import subprocess

from belt import findings
from belt.skipped import skipped

NAME = "lint:release-planned"
TRAILER = "Planned-At:"
PLANNED = re.compile(r"Planned-At: (?P<sha>[0-9a-f]{40})")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run git in the working directory and capture it.

    Returns:
        The run, unchecked: a refusal is an answer here.

    """
    return subprocess.run(["git", *args], capture_output=True, text=True)


def trailers() -> list[str] | None:
    """Read HEAD's `Planned-At:` lines, from every line of its message.

    Returns:
        The lines, none for a commit that is not a release commit; None
        in a checkout with no HEAD.

    """
    read = git("log", "-1", "--format=%B", "HEAD")
    if read.returncode:
        return None
    return [line for line in read.stdout.split("\n") if line.startswith(TRAILER)]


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


def judged(lines: list[str]) -> int:
    """Judge a release commit's Planned-At lines against HEAD^.

    Returns:
        0 when the release lands where it was planned.

    Raises:
        RefusedError: it lands elsewhere.
        ExceptionGroup: the trailer is not one sha, HEAD has no parent,
            or both, one refusal each.

    """
    matched = PLANNED.fullmatch(lines[0]) if len(lines) == 1 else None
    parent = git("rev-parse", "--verify", "HEAD^").stdout.strip()
    unjudged: list[findings.RefusedError] = []
    if matched is None:
        unjudged.append(
            findings.RefusedError(
                "HEAD's Planned-At trailer is not one full commit sha:", lines
            )
        )
    if not parent:
        plan = f"; it was planned at {matched['sha']}" if matched else ""
        unjudged.append(
            findings.RefusedError(f"HEAD has no parent in this checkout{plan}")
        )
    if matched is None or not parent:
        raise ExceptionGroup("the release commit cannot be judged", unjudged)
    planned = matched["sha"]
    if parent != planned:
        raise findings.RefusedError(
            f"the release was planned at {planned} but lands on {parent}:",
            [
                f"{between(planned, parent)} would ship without release notes;",
                "the Release PR is regenerated on the next push (#1472)",
            ],
        )
    print(f"{NAME}: the release lands on {planned}, where it was planned")
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Judge HEAD's Planned-At trailer, or say whether HEAD carries one.

    Returns:
        0 when the release lands where it was planned, when HEAD is not
        a release commit, and in `planned` mode; `judged` raises the
        refusals.

    """
    parser = argparse.ArgumentParser(
        prog="belt release-planned",
        description="A release commit lands on the commit it was planned at",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        choices=("planned",),
        metavar="planned",
        help="print release=true or release=false, for GITHUB_OUTPUT",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    lines = trailers()
    if args.mode:
        print(f"release={'true' if lines else 'false'}")
        return 0
    if lines is None:
        return skipped("no HEAD commit")
    if not lines:
        return skipped("HEAD carries no Planned-At trailer, not a release commit")
    return judged(lines)
