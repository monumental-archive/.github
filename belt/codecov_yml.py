"""lint:codecov-yml: no repository tracks a Codecov config.

The task's file has the rule; this is its body
(#2706). Codecov is the badge feed and nothing else (#1532): the org
turns Codecov's statuses off once, in its Global YAML, and a
repository's own file overrides it. Every name Codecov reads (the
twelve of `{,dev/,.github/}{codecov,.codecov}.{yml,yaml}`) is refused
if tracked.

Usage:
  belt codecov-yml

Exit 0 with one line when none is tracked; 1 with the finding naming
each tracked one.
"""

import argparse

from belt import findings, workflow_command
from belt.tracked import tracked

NAME = "lint:codecov-yml"
# Every file Codecov reads its config from, in a repository.
NAMES = tuple(
    f"{where}{stem}.{suffix}"
    for where in ("", "dev/", ".github/")
    for stem in ("codecov", ".codecov")
    for suffix in ("yml", "yaml")
)


def main(argv: list[str]) -> int:
    """Refuse a tracked Codecov config.

    Returns:
        0 when none is tracked; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: one is tracked, each named.

    """
    argparse.ArgumentParser(
        prog="belt codecov-yml", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    found = tracked(*NAMES)
    if found:
        raise findings.RefusedError(
            "tracked Codecov config overrides the org's Global YAML:",
            [
                *found,
                "the org turns Codecov's statuses off once, org-wide (#1532);",
                "remove the file; docs/runbook.md's Codecov entry holds the rule",
            ],
        )
    workflow_command.say(
        f"{NAME}: no Codecov config tracked; the org's Global YAML applies"
    )
    return 0
