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

WHY NOT mise's `global` FLAG, which is the obvious answer and was the
first build: it is right in a consumer and WRONG IN THE CANON, and it
fails in the direction that matters. `global` describes how a config
was LOADED, not whose it is. The canon carries the belt in its own
tree, `$/.github/actions/canon` links `.org-canon` to that same tree
when the canon calls itself, and mise then sees one file by two paths
and classifies it as the project's. Measured on the runner (mise
2026.8.10): every belt audit task came back `global: false`, the reader
reported the belt absent, and the canon's own gate went red. It did NOT
reproduce under mise 2026.8.3 locally, which is the whole argument
against the flag: the answer moved with the tool version and the
deployment shape, and neither is a fact about who owns a task.

So the belt's tasks are identified by THE FILE THAT DEFINES THEM, which
is a file we hold: the `audit:*` keys of the belt config's `[tasks]`.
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
from typing import TYPE_CHECKING

from belt import decoded, findings, mise_tasks
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

PREFIX = "audit:"


def belt_audits(config: Path) -> set[str]:
    """Name the audit tasks the belt config defines.

    Returns:
        The names.

    Raises:
        findings.RefusedError: the config cannot be read, or defines
            none.

    """
    try:
        table = decoded.toml_file(config)
    except OSError as err:
        raise findings.RefusedError(
            f"{config} missing — the belt's own task list is what",
            [
                "every other audit task is measured against; without it nothing can be",
                "called this repository's own",
            ],
        ) from err
    tasks = table.get("tasks")
    names = (
        {t for t in tasks if t.startswith(PREFIX)}
        if decoded.is_object(tasks)
        else set()
    )
    # The belt carries two dozen audit tasks. None means the file is not
    # the one this reader thinks it is reading, and every answer would be
    # "all of them are yours".
    if not names:
        raise findings.RefusedError(
            f"no audit:* tasks found in {config} — the belt config is",
            [
                (
                    "unreadable or has changed shape; refusing to call every"
                    " audit task this"
                ),
                "repository's own",
            ],
        )
    return names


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
    belt = belt_audits(MISE / "config.toml")
    return sorted(set(listed()) - belt)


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
