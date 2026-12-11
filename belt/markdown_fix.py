"""fix:markdown: rumdl writes its fixes to the tracked markdown.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the markdown (belt/selections.py) and hands it to
`rumdl check --fix` at the delivered config, `mise/rumdl.toml` in the
package's own tree, on the fixer contract (#2496): `--fail-on never`,
so what remains is lint:markdown's to report. No markdown tracked is
the task's skip.

Usage:
  belt markdown-fix

Exit 0 on a skip; otherwise rumdl's own status.
"""

import argparse

from belt import selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE


def main(argv: list[str]) -> int:
    """Write rumdl's fixes to the tracked markdown.

    Returns:
        0 on a skip, else rumdl's worst status; argparse's 2 on a usage
        error.

    """
    argparse.ArgumentParser(
        prog="belt markdown-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("markdown")
    if not files:
        return skipped("no markdown tracked")
    rumdl = ["rumdl", "check", "--config", str(MISE / "rumdl.toml")]
    return tool_run.over([*rumdl, "--fix", "--fail-on", "never"], files)
