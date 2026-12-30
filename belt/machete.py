"""lint:machete: no unused Rust dependency, read statically.

The task's file has the rule; this is its body
(#2706). Reads the Cargo manifests (belt/selections.py) and hands them
to cargo-machete. No Cargo.toml tracked is the task's skip.

Usage:
  belt machete

Exit 0 when cargo-machete is clean; otherwise its own status, its
report its own words.
"""

import argparse

from belt import selections, tool_run, workflow_command
from belt.skipped import skipped

NAME = "lint:machete"


def main(argv: list[str]) -> int:
    """Look for unused dependencies in the tracked manifests.

    Returns:
        0 on a skip or a pass, else cargo-machete's worst status;
        argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt machete", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    manifests = selections.selected("cargo-manifests")
    if not manifests:
        return skipped("no Cargo.toml tracked")
    status = tool_run.over(["cargo-machete"], manifests)
    if status != 0:
        return status
    workflow_command.say(f"{NAME}: no unused dependencies")
    return 0
