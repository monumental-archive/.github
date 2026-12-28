"""List this repository's OWN audit:* tasks (#704, #3305).

    belt own-audits

prints, for $GITHUB_OUTPUT, `any=true|false` and `tasks=<JSON list>`,
one `{"task": "<name>"}` for each: the matrix repo-own-audits.yml runs,
a job for each task. It runs none of them.

`tasks()` is the one reader of "which audit:* tasks does THIS repository
define", as the canon identity has one reader (#579). Two callers need
the set: this command, whose list the workflow runs, and
`lint:audit-scheduled` (belt/audit_scheduled.py), which proves something
runs them. A fact derived at two sites with no join is exactly the seam
#358 named.

The belt's tasks are identified by THE FILES THAT DEFINE THEM, which are
files we hold: the `audit:*` names in the belt's own `mise/tasks`, the
tree this package runs from. Never by what mise says of a task's origin,
which describes how a file was reached and not whose it is.

Everything mise lists that is not in that set belongs to the
repository. A consumer that overrides a belt task name keeps the belt's
leg, which already runs `mise run audit:<name>` and so resolves to the
override: the task still runs, exactly once.

FAILS CLOSED. Every failure is a refusal and no list, never an empty
list, because an empty list is indistinguishable from "this repo
defines no audits", which is a green result. A check that cannot
enumerate says so (#568).
"""

from __future__ import annotations

import argparse
import json

from belt import findings, mise_config, mise_tasks

PREFIX = "audit:"


def belt_audits() -> set[str]:
    """Name the audit tasks the belt defines.

    Returns:
        The names.

    """
    return {name for name in mise_config.belt_tasks() if name.startswith(PREFIX)}


def listed() -> list[str]:
    """List every audit task mise shows here, hidden ones left out.

    Returns:
        The names.

    Raises:
        findings.RefusedError: mise cannot list them, in its words and
            why no list is the answer.

    """
    try:
        every = mise_tasks.tasks()
    except findings.RefusedError as err:
        raise findings.RefusedError(
            f"{err} — refusing to report an empty",
            ["audit set, which would read as 'this repository defines none'"],
        ) from err
    names = [name for name, task in every.items() if not task.get("hide")]
    return [n for n in names if n.startswith(PREFIX)]


def tasks() -> list[str]:
    """Name the audit tasks this repository defines, the belt's left out.

    Names that cannot be enumerated are refused, never an empty list.

    Returns:
        The names, sorted, each once (none is an answer).

    """
    return sorted(set(listed()) - belt_audits())


def main(argv: list[str]) -> int:
    """Print whether this repository defines an audit task, and the matrix.

    Tasks that cannot be enumerated are refused (`tasks`), and nothing
    is printed.

    Returns:
        0.

    """
    argparse.ArgumentParser(
        prog="belt own-audits",
        description="List this repository's own audit:* tasks",
    ).parse_args(argv)
    matrix = [{"task": name} for name in tasks()]
    print(f"any={'true' if matrix else 'false'}")
    print(f"tasks={json.dumps(matrix, separators=(',', ':'))}")
    return 0
