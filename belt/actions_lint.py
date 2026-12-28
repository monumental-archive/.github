"""lint:actions: arbitre on the tracked workflows, actions and templates.

The task's file has the reasons, and docs/tooling-verdicts.md the
standup; this is the command its file starts (#2007, #2706, #3538).
belt/arbitre.py has the config, the files and how shellcheck is started;
with no file, the command says it skipped. `--no-online` holds the gate
to the files, whatever `ARBITRE_ONLINE` says.

Usage:
  belt actions-lint

Exit 0 when arbitre passes; 1 with one refusal when it reports (its own
report is above it); arbitre's own status, with a refusal that says so,
when it could not go on, a file it cannot read or no shellcheck among the
causes; 2 on a usage error; 127 with no arbitre on PATH.
Stdlib only.
"""

from __future__ import annotations

import argparse

from belt import arbitre, findings, tool_run
from belt.skipped import Skip, skipped


def main(argv: list[str]) -> int:
    """Run arbitre on the tracked workflows, actions and templates.

    Returns:
        0 when it passes, or there is no such file; argparse's 2 on a
        usage error.

    Raises:
        findings.RefusedError: arbitre reported (its report above), or
            could not go on (its own status, its words above).

    """
    parser = argparse.ArgumentParser(
        prog="belt actions-lint",
        description="Run arbitre on the tracked workflows, actions and templates",
    )
    parser.parse_args(argv)
    files = arbitre.files()
    if isinstance(files, Skip):
        return skipped(files.why)
    command = [*arbitre.COMMAND, "--no-online"]
    status = tool_run.over(command, files, arbitre.environment())
    if status == arbitre.REPORTED:
        raise findings.RefusedError(
            "arbitre findings above — fix:actions writes the fixes it has, the"
            " rest by hand"
        )
    if status:
        raise findings.RefusedError(
            f"arbitre exited {status}: it could not judge every file, and says why"
            " above",
            status=status,
        )
    return 0
