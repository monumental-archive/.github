"""lint:markdown: rumdl's full rule set over the tracked markdown.

The task's file has the rule; this is its body
(#2706). Reads the markdown (belt/selections.py) and hands it to
`rumdl check` at the delivered config, `mise/rumdl.toml` in the
package's own tree. No markdown tracked is the task's skip.

Usage:
  belt markdown-lint

Exit 0 when rumdl is clean; otherwise rumdl's report, in its own words,
then one refusal: naming fix:markdown, status 1, where it reported
findings, and with rumdl's own status where it could not judge (#3999).
"""

import argparse

from belt import findings, selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE

# rumdl's status for findings.
REPORTED = 1


def main(argv: list[str]) -> int:
    """Lint the tracked markdown.

    Returns:
        0 on a skip or a pass; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: rumdl reported findings, or could not judge.

    """
    argparse.ArgumentParser(
        prog="belt markdown-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.files("markdown")
    if not files:
        return skipped("no markdown tracked")
    rumdl = ["rumdl", "check", "--config", str(MISE / "rumdl.toml")]
    status = tool_run.over(rumdl, files)
    if refused := tool_run.unjudged("rumdl", status, REPORTED):
        raise refused
    if status != 0:
        raise findings.RefusedError(
            "findings above — run fix:markdown for the fixable ones; the rest by hand"
        )
    return 0
