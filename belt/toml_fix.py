"""fix:toml: taplo rewrites the tracked TOML to the org's format.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the tracked TOML outside vendor/, the files lint:toml
judges (belt/toml_lint.py), and hands them to `taplo fmt` at the
delivered config, `mise/taplo-org.toml` in the package's own tree. No
TOML tracked is said as the task has always said it: nothing to fix
(#2765 holds whether it becomes a skip line).

Usage:
  belt toml-fix

Exit 0 when there is nothing to fix; otherwise taplo's own status.
"""

import argparse

from belt import toml_lint, tool_run
from belt.tracked import tracked
from belt.tree import MISE

NAME = "fix:toml"


def main(argv: list[str]) -> int:
    """Format the tracked TOML.

    Returns:
        0 when none is tracked, else taplo's worst status; argparse's 2
        on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt toml-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked(*toml_lint.TOML)
    if not files:
        print(f"{NAME}: no TOML tracked, nothing to fix")
        return 0
    return tool_run.over(
        ["taplo", "fmt", "--config", str(MISE / "taplo-org.toml")], files
    )
