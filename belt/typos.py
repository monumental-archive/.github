"""lint:typos: spell-check every tracked file's contents and name.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Hands every tracked file to typos at the delivered config,
`mise/typos.toml` in the package's own tree, its own excludes honoured
on the named files (`--force-exclude`). An empty tree is the task's
skip.

Usage:
  belt typos

Exit 0 on a skip; otherwise typos' own status, its report its own
words.
"""

import argparse

from belt import tool_run
from belt.skipped import skipped
from belt.tracked import tracked
from belt.tree import MISE


def main(argv: list[str]) -> int:
    """Spell-check the tracked files.

    Returns:
        0 on a skip, else typos' worst status; argparse's 2 on a usage
        error.

    """
    argparse.ArgumentParser(
        prog="belt typos", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked()
    if not files:
        return skipped("empty tree")
    return tool_run.over(
        ["typos", "--force-exclude", "-c", str(MISE / "typos.toml")], files
    )
