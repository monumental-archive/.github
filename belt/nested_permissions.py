"""lint:nested-permissions: every nested `uses:` job states its permissions.

A `uses:` job with no `permissions:` block inherits the WORKFLOW-level
default of the file it is written in, never its caller's grant, so the
called workflow asks for more than its calling job holds and the run
dies as `startup_failure` with no jobs and no log. The task's file has
the history; this is its logic (#1911).

A job of the parsed document (belt/workflow_yaml.py, #3453) with a
`uses` and no `permissions` is an offender, named `<file>:<job>`, in
reusable workflows and caller stubs alike. A file with no `uses:` job
has nothing to state, and is not counted.

Usage:
  belt nested-permissions

checks the tracked workflows (belt/selections.py), and with none says
it skipped. Exit 0 with one summary line, 1 with every offender named,
2 on a usage error or a workflow that cannot be read or parsed. Stdlib
only, and yq.
"""

from __future__ import annotations

import argparse

from belt import decoded, findings, selections, workflow_command, workflow_yaml
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
TAIL = [
    "it inherits the workflow-level default, not the caller grant —",
    "state exactly what the called workflow needs, or the run dies as",
    "startup_failure with no jobs and no log.",
]


def read(name: str) -> dict[str, dict[str, object]]:
    """Read the `uses:` jobs of one workflow.

    Returns:
        Job id to the job's mapping, in file order.

    Raises:
        findings.RefusedError: the file cannot be read or parsed.

    """
    try:
        jobs = workflow_yaml.jobs(workflow_yaml.document(name))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=name, status=EXIT_ERROR) from err
    return {job: held for job, held in jobs.items() if "uses" in held}


def main(argv: list[str]) -> int:
    """Check every tracked workflow.

    Returns:
        0 when every nested `uses:` job states its permissions, or there
        is no workflow; EXIT_RED when one does not.

    """
    parser = argparse.ArgumentParser(
        prog="belt nested-permissions", description="Check every tracked workflow"
    )
    parser.parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    bad: list[str] = []
    checked = 0
    for name in workflows:
        called = read(name)
        checked += bool(called)
        bad += [
            f"{name}:{job}" for job, held in called.items() if "permissions" not in held
        ]
    if bad:
        findings.finding(
            "", "nested uses: job with no permissions block:", [*bad, *TAIL]
        )
        return EXIT_RED
    workflow_command.say(
        f"lint:nested-permissions: {checked} workflow(s) with uses: jobs clean"
    )
    return 0
