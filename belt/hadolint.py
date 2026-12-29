"""lint:hadolint: every tracked Dockerfile, every severity a failure.

The task's file has the rule; this is its body
(#2706). Reads the Dockerfiles (belt/selections.py) and hands them to
hadolint at `--failure-threshold style`, with its ignore pragmas
refused. No Dockerfile tracked is the task's skip.

Usage:
  belt hadolint

Exit 0 with the count when hadolint is clean; otherwise hadolint's own
status, its report its own words.
"""

import argparse

from belt import selections, tool_run, workflow_command
from belt.skipped import skipped

NAME = "lint:hadolint"


def main(argv: list[str]) -> int:
    """Lint the tracked Dockerfiles.

    Returns:
        0 on a skip or a pass, else hadolint's worst status; argparse's 2
        on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt hadolint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("dockerfiles")
    if not files:
        return skipped("no Dockerfile tracked")
    status = tool_run.over(
        [
            "hadolint",
            "--failure-threshold",
            "style",
            "--disable-ignore-pragma",
            "--no-color",
        ],
        files,
    )
    if status != 0:
        return status
    workflow_command.say(f"{NAME}: {len(files)} Dockerfile(s) clean at style threshold")
    return 0
