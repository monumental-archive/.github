"""fix:actions: pinact pins every `uses:` and writes its version comment.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the action files (belt/selections.py) and hands them to
`pinact run` at the delivered config, `mise/pinact.yaml` in the
package's own tree. No action file tracked is the task's skip.

Usage:
  belt actions-fix

Exit 0 on a skip; otherwise pinact's own status.
"""

import argparse

from belt import selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE


def main(argv: list[str]) -> int:
    """Pin the tracked workflows' and actions' references.

    Returns:
        0 on a skip, else pinact's worst status; argparse's 2 on a usage
        error.

    """
    argparse.ArgumentParser(
        prog="belt actions-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    return tool_run.over(
        ["pinact", "run", "--config", str(MISE / "pinact.yaml")], files
    )
