"""lint:editorconfig: whole-file hygiene against the tracked .editorconfig.

The task's file has the rule; this is its body
(#2706). Hands every tracked file outside vendor/ and `.mise/locks/`,
which `mise lock` writes (#3280), to editorconfig-checker, the
indent-size check off. A tracked
`.editorconfig` is required (#403): without one every check passes
vacuously, so its absence is refused before the checker runs. An empty
tree is the task's skip.

Usage:
  belt editorconfig

Exit 0 with the count when the checker is clean; 1 with the finding
when no .editorconfig is tracked; otherwise the checker's own status,
its report its own words.
"""

import argparse

from belt import findings, tool_run, workflow_command
from belt.selections import NOT_LOCK_TREES, VENDOR
from belt.skipped import skipped
from belt.tracked import tracked

NAME = "lint:editorconfig"
CONFIG = ".editorconfig"


def main(argv: list[str]) -> int:
    """Check the tracked files against the tracked .editorconfig.

    Returns:
        0 on a skip or a pass, else the checker's worst status;
        argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: no .editorconfig is tracked.

    """
    argparse.ArgumentParser(
        prog="belt editorconfig", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked(VENDOR, NOT_LOCK_TREES)
    if not files:
        return skipped("empty tree")
    if CONFIG not in files:
        raise findings.RefusedError(
            "no .editorconfig tracked — run mise run fix:canon-files (#403)",
            ["without it every editorconfig-checker check vacuously passes"],
        )
    status = tool_run.over(["editorconfig-checker", "--disable-indent-size"], files)
    if status != 0:
        return status
    workflow_command.say(f"{NAME}: {len(files)} file(s) checked")
    return 0
