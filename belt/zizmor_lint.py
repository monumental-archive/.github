"""lint:zizmor: zizmor's audits that read only the files, at their maximum.

The task's file has the reasons; this is the command its file starts
(#2706). It reads the action files (belt/selections.py), and with none
says it skipped. zizmor honours a `# zizmor: ignore[<audit>]` comment
without checking that it ignores anything; lint:actions reds one that
does not (#2370, #3538).

Usage:
  belt zizmor-lint

Exit 0 on a skip or a pass, otherwise zizmor's own status, its report its
own words; 2 on a usage error; 127 with no zizmor on PATH.
"""

import argparse

from belt import selections, tool_run
from belt.skipped import skipped

# The tool's maximum that reads only the files.
COMMAND = ("zizmor", "--offline", "--persona=auditor")


def main(argv: list[str]) -> int:
    """Run zizmor over the tracked workflows and actions, offline.

    Returns:
        0 on a skip or a pass, else zizmor's worst status; argparse's 2
        on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt zizmor-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    return tool_run.over([*COMMAND], files)
