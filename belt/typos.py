"""lint:typos: spell-check tracked files, contents and names, bar vendor/.

The task's file has the rule; this is its body
(#2706). Hands every tracked file outside vendor/, whose spelling is its
upstream's (#3917), to typos at the delivered config, `mise/typos.toml`
in the package's own tree, its own excludes honoured on the named files
(`--force-exclude`). An empty tree is the task's
skip.

Usage:
  belt typos

Exit 0 on a skip; otherwise typos' own status, its report its own
words.
"""

import argparse

from belt import tool_run, tracked
from belt.selections import VENDOR
from belt.skipped import skipped
from belt.tree import MISE


def main(argv: list[str]) -> int:
    """Spell-check the tracked files outside vendor/.

    Returns:
        0 on a skip, else typos' worst status; argparse's 2 on a usage
        error.

    """
    argparse.ArgumentParser(
        prog="belt typos", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked.files(VENDOR)
    if not files:
        return skipped("empty tree")
    return tool_run.over(
        ["typos", "--force-exclude", "-c", str(MISE / "typos.toml")], files
    )
