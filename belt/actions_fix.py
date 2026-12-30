"""fix:actions: arbitre writes the fixes it has, and pins every `uses:`.

The task's file has the rule; this is its body (#2706, #3538).
belt/arbitre.py has the config and the files; with none, the command says
it skipped. Online, arbitre writes a tag as the commit it points to with
its version beside it, and the version comment a pin lacks. Where the run
is offline (belt/offline.py) it asks GitHub nothing, and writes the fixes
that need no lookup (#3753). What it has no fix for is lint:actions' to
report (#2496).

Usage:
  belt actions-fix

Exit 0 when arbitre ran, whatever it left, and on a skip; otherwise
arbitre's own status: 2 for a command line it refuses, 3 where it could
not go on, a lookup GitHub did not answer among them (`--online=strict`).
"""

import argparse

from belt import arbitre, offline, tool_run
from belt.skipped import Skip, skipped


def main(argv: list[str]) -> int:
    """Write arbitre's fixes to the tracked workflows, actions and templates.

    Returns:
        0 when arbitre ran, or on a skip; else its worst status;
        argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt actions-fix", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = arbitre.files()
    if isinstance(files, Skip):
        return skipped(files.why)
    online = "--no-online" if offline.asked() else "--online=strict"
    command = [*arbitre.COMMAND, online, "--fix"]
    status = tool_run.over(command, files, arbitre.environment())
    return 0 if status == arbitre.REPORTED else status
