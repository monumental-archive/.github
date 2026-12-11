"""fix:python: ruff's safe fixes, then ruff's format, over the tracked Python.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the Python (belt/selections.py) and hands it to ruff at
the delivered config, `mise/ruff.toml` in the package's own tree:
`ruff check --fix --exit-zero`, then `ruff format`, the formatter last
(#2496). No Python tracked is the task's skip.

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
    """Fix, then format, the tracked Python.

    Returns:
        0 on a skip or when both ran clean, else the first red ruff's
        worst status; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt python-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("python")
    if not files:
        return skipped("no Python tracked")
    config = str(MISE / "ruff.toml")
    status = tool_run.over(
        ["ruff", "check", "--config", config, "--fix", "--exit-zero"], files
    )
    if status != 0:
        return status
    return tool_run.over(["ruff", "format", "--config", config], files)
