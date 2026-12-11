"""lint:yaml: yamllint's full rule inventory over the hand-written YAML.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Hands the tracked `*.yml` and `*.yaml` outside vendor/ to
yamllint at the delivered config, `mise/yamllint.yaml` in the
package's own tree, warnings red (`--strict`). None tracked is the
task's skip.

Usage:
  belt yaml-lint

Exit 0 on a skip; otherwise yamllint's own status, its report its own
words.
"""

import argparse

from belt import tool_run
from belt.skipped import skipped
from belt.tracked import tracked
from belt.tree import MISE

# The YAML judged: every tracked file of either suffix, a vendored tree
# left out.
YAML = (":!vendor/**", "*.yml", "*.yaml")


def main(argv: list[str]) -> int:
    """Lint the tracked YAML.

    Returns:
        0 on a skip, else yamllint's worst status; argparse's 2 on a
        usage error.

    """
    argparse.ArgumentParser(
        prog="belt yaml-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked(*YAML)
    if not files:
        return skipped("no hand-written YAML tracked")
    return tool_run.over(
        ["yamllint", "-c", str(MISE / "yamllint.yaml"), "--strict"], files
    )
