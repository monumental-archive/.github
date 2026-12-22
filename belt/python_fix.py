"""fix:python: ruff's safe fixes, then its format, over what lint:python reads.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the Python and ruff's configuration files
(belt/selections.py) and hands them to ruff at the delivered config,
`mise/ruff.toml` in the package's own tree: `ruff check --fix
--exit-zero`, then `ruff format`, the formatter last (#2496). In a
configuration file the fix writes a renamed or coded selector as the
rule's current name (#2851), and the formatter changes nothing. No
Python and no ruff config tracked is the task's skip.

Usage:
  belt python-fix

Exit 0 when both ran; otherwise the first red one's status, and the
formatter does not run after a red fixer.
"""

import argparse

from belt import selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE


def main(argv: list[str]) -> int:
    """Fix, then format, the tracked Python and ruff configs.

    Returns:
        0 on a skip or when both ran clean, else the first red ruff's
        worst status; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt python-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("python") + selections.selected("ruff-configs")
    if not files:
        return skipped("no Python or ruff config tracked")
    config = str(MISE / "ruff.toml")
    status = tool_run.over(
        ["ruff", "check", "--config", config, "--fix", "--exit-zero"], files
    )
    if status != 0:
        return status
    return tool_run.over(["ruff", "format", "--config", config], files)
