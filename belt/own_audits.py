"""List this repository's OWN audit:* tasks (#704, #3305).

    belt own-audits

writes to $GITHUB_OUTPUT `any`, `true` or `false`, and `tasks`, a JSON list:
the matrix repo-own-audits.yml runs, a job for each task on each Linux
platform the repository's `shards.toml` names (#3910). An entry is its
`task`, its job's `name` and the `image` it runs on
(belt/gate_table.py's `linux_runners`). It runs none of them.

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

THE REPOSITORY'S ARE READ FROM ITS TRACKED FILES (#3550), where the gate's
plan reads its tasks too (mise_config.task_table), and mise is not asked:
it runs a config's templates to list the tasks, and `lint:audit-scheduled`
runs in the gate before anything of the repository's does. A lint row of the
gate then holds the reading to mise's own listing (belt/gate_shard.py), so
an audit defined where it does not look is red there, by name. One that is
hidden is left out. A config that does not decode is a refusal and never an
empty list, which would read as "this repo defines no audits", a green
result (#568).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from belt import gate_table, inputs, mise_config, workflow_command
from belt.tracked import tracked

PREFIX = "audit:"


def belt_audits() -> set[str]:
    """Name the audit tasks the belt defines.

    Returns:
        The names.

    """
    return {name for name in mise_config.belt_tasks() if name.startswith(PREFIX)}


def tasks() -> list[str]:
    """Name the audit tasks this repository defines, the belt's left out.

    A tracked config that does not decode is `mise_config.read`'s refusal.

    Returns:
        The names, sorted (none is an answer).

    """
    table = mise_config.task_table(tracked(), Path())
    own = table.keys() - belt_audits()
    return sorted(
        name for name in own if name.startswith(PREFIX) and not table[name].get("hide")
    )


def main(argv: list[str]) -> int:
    """State whether this repository defines an audit task, and the matrix.

    Returns:
        0.

    """
    argparse.ArgumentParser(
        prog="belt own-audits",
        description="List this repository's own audit:* tasks",
    ).parse_args(argv)
    runners = gate_table.linux_runners()
    matrix = [
        {"task": task, "name": f"{task}{runner.where}", "image": runner.image}
        for task in tasks()
        for runner in runners
    ]
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")),
        {
            "any": json.dumps(bool(matrix)),
            "tasks": json.dumps(matrix, separators=(",", ":")),
        },
    )
    return 0
