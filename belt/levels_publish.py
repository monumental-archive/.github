"""Publish the measured levels to this repository's levels branch.

`level.yml`'s publish step runs this as its one command (#2191); before
that it was `mise/levels-publish.sh`, moved out of the workflow when
routing its refusal through the canon's finding writer grew the block
past its ceiling (#1934, #1352).

The good judgments are published before the run goes red: a cell
judged before that cannot be judged now (stele level's exit 4, read
into `investigate` by the step before) is refused after the push.

Run from the job's workspace, with the rendered cells in `levels/`.
Inputs: `GH_TOKEN` and `GITHUB_REPOSITORY` from the environment, and
`--investigate`, stele level's status (0 or 4).
"""

from __future__ import annotations

import argparse
import os
import subprocess

from belt import findings

LEVELS = "levels"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
REGRESSION = (
    "a cell that was judged before cannot be judged now"
    " — investigate; good reports were not overwritten"
)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    investigate: str


def git(*args: str) -> None:
    """Run `git` in the levels directory, exiting with its status on failure.

    Raises:
        SystemExit: `git` failed, with its exit status.

    """
    done = subprocess.run(["git", *args], cwd=LEVELS)
    if done.returncode != 0:
        raise SystemExit(done.returncode)


def main(argv: list[str]) -> int:
    """Commit the cells, force-push them, then refuse a regression.

    Returns:
        0 when published with nothing to investigate; 1 for a
        regression (after the push).

    Raises:
        findings.RefusedError: an input is not set, by name.

    """
    parser = argparse.ArgumentParser(
        prog="levels-publish",
        description="Publish the measured levels to the levels branch",
    )
    parser.add_argument(
        "--investigate",
        required=True,
        choices=("0", "4"),
        help="stele level's status: 4 is a cell that can no longer be judged",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    for name in ("GH_TOKEN", "GITHUB_REPOSITORY"):
        if not os.environ.get(name):
            raise findings.RefusedError(
                f"{name}: parameter null or not set", annotate=True
            )
    token = os.environ["GH_TOKEN"]
    repository = os.environ["GITHUB_REPOSITORY"]
    git("init", "-q", "-b", LEVELS)
    git(
        "config",
        "user.name",  # pragma: no mutate -- git reads a config key in any case
        BOT_NAME,
    )
    git(
        "config",
        "user.email",  # pragma: no mutate -- git reads a config key in any case
        BOT_EMAIL,
    )
    git("add", "-A")
    git(
        "commit",
        "-q",
        "-m",
        "chore: publish measured levels",
        "-m",
        f"Rendered by stele level in {repository}; this repository judges itself.",
    )
    git(
        "push",
        "-q",
        "--force",
        f"https://x-access-token:{token}@github.com/{repository}.git",
        f"{LEVELS}:{LEVELS}",
    )
    if args.investigate != "0":
        findings.finding("", REGRESSION, annotate=True)
        return 1
    return 0
