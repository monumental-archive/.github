"""lint:action-pins: every `uses:` carries a version comment beside its SHA.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the action files (belt/selections.py) and hands them to
pinact at the delivered config, `mise/pinact.yaml` in the package's own
tree, offline and writing nothing (`--fix=false --no-api`). No action
file tracked is the task's skip.

Usage:
  belt action-pins

Exit 0 with `ok` when pinact is; otherwise pinact's own status, its
report its own words.
"""

import argparse

from belt import selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE

NAME = "lint:action-pins"


def main(argv: list[str]) -> int:
    """Check the tracked workflows' and actions' pins, offline.

    Returns:
        0 on a skip or a pass, else pinact's worst status; argparse's 2
        on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt action-pins", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    pinact = ["pinact", "run", "--config", str(MISE / "pinact.yaml")]
    status = tool_run.over([*pinact, "--fix=false", "--no-api"], files)
    if status != 0:
        return status
    print(f"{NAME}: ok")
    return 0
