"""lint:audit-scheduled: every audit:* task has a workflow that runs it.

A check nobody runs is a claim, not a check (#358 seam 1). The task's
file has the history and the two halves' reasons
(#704, #1355, #1858); this is its logic (#1911).

Half 1, the BELT's audit tasks, only in the tree that is the belt
(`mise/include/base.toml`, tracked in the working directory): each task
belt/own_audits.py's `belt_audits` names must be started in a workflow's
`run`. An audit is one belt command (#3559), so it is started as `mise
run audit:<n>`, or, in a job that starts no mise in its checkout, as the
command its task file starts: `python -I "${CANON_PATH:?}" <command>`.

Half 2, this repository's OWN audit tasks (belt/own_audits.py's
`tasks`, read in process), everywhere: none is the ordinary answer;
with no workflow at all they are red; otherwise a job that calls the
canon's repo-own-audits.yml runs them all, or each must appear as
`mise run <task>` in a workflow's `run`.

The workflows searched are the tracked files of belt/selections.py's
`workflows`, read in process (#2706): GitHub runs a workflow only from
those, so nothing else in the directory schedules a task. Each is
read through belt/workflow_yaml.py (#3457), so a comment schedules
nothing, and `run` and `uses` are read however the YAML spells them. A
name or a command matches when no `[a-z-]` follows it, so `audit:fuzz`
is not `audit:fuzz-long`.

Usage:
  belt audit-scheduled

The canon's OWNER/REPO (security/identity.toml, `identity.repository`) is
read when there are own tasks and workflows. Exit 0 with each half's
line, 1 on a finding or when the belt's tasks, the own tasks or the
canon cannot be read, 2 on a workflow that cannot be read.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import NamedTuple

from belt import (
    decoded,
    findings,
    identity,
    mise_config,
    own_audits,
    run_values,
    selections,
    tracked,
    workflow_yaml,
)
from belt.tree import ROOT

EXIT_ERROR = 2
BELT = "mise/include/base.toml"
NAME = "lint:audit-scheduled"
# The belt command a task file starts, from the tree the file is in.
STARTED = re.compile(
    r'^python -I "\$\{MISE_TASK_DIR:\?\}/\.\./\.\./\.\." (.+)$', re.MULTILINE
)


class Workflow(NamedTuple):
    """What a workflow runs: the text of each `run`, each `uses` reference."""

    commands: list[str]
    references: list[str]


def read(path: Path) -> Workflow:
    """Read what one workflow runs.

    Returns:
        Its commands and its references.

    Raises:
        findings.RefusedError: it cannot be read, is not UTF-8 or is not
            YAML, the file its subject, ending EXIT_ERROR.

    """
    try:
        references = [used.reference for used in workflow_yaml.uses(path)]
        return Workflow([run.text for run in run_values.runs(path)], references)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            str(err), subject=str(path), status=EXIT_ERROR
        ) from err


def by_name(task: str) -> str:
    """Spell a task as a step starts it through mise.

    Returns:
        `mise run <task>`.

    """
    return f"mise run {task}"


def belt_starts() -> dict[str, list[str]]:
    """Spell every way a workflow starts each of the belt's audits.

    Returns:
        Each audit task, sorted, to its start by name and that of the
        command its file starts.

    """
    tasks = mise_config.belt_tasks()
    files = {
        task: ROOT / decoded.as_str(tasks[task].get("file"), f"{task}'s file")
        for task in sorted(own_audits.belt_audits())
    }
    return {
        task: [
            by_name(task),
            *(
                f'python -I "${{CANON_PATH:?}}" {start[1]}'
                for start in STARTED.finditer(decoded.text_file(file))
            ),
        ]
        for task, file in files.items()
    }


def runs(workflows: list[Workflow], *starts: str) -> bool:
    """Say whether a workflow runs a task, however it is started.

    Returns:
        True when some command holds one of `starts` with no `[a-z-]` after.

    """
    run = re.compile(rf"({'|'.join(map(re.escape, starts))})([^a-z-]|$)")
    return any(run.search(text) for flow in workflows for text in flow.commands)


def belt_half(audits: dict[str, list[str]], workflows: list[Workflow]) -> None:
    """Hold the belt's audit tasks to a scheduling workflow."""
    bad = "".join(
        f" {t}" for t, starts in audits.items() if not runs(workflows, *starts)
    )
    if bad:
        findings.finding(
            "",
            f"belt audit task(s) no workflow ever runs:{bad}",
            [
                (
                    "schedule each in .github/workflows/ (slsa.yml or a sibling,"
                    " publish.yml, a"
                ),
                (
                    "repo-*.yml subject workflow or repo-mutants.yml) or delete the"
                    " task — a check"
                ),
                "nobody runs is a claim, not a check (#358 seam 1).",
            ],
        )
        return
    print(f"{NAME}: {len(audits)} belt audit task(s), every one scheduled", flush=True)


def own_half(own: list[str], workflows: list[Workflow], canon: str | None) -> None:
    """Hold this repository's own audit tasks to a workflow.

    `canon` is the canon's OWNER/REPO, None when no workflow is named:
    the canon is read only when there is a workflow to search.
    """
    if canon is None:
        findings.finding(
            "",
            "repo-defined audit task(s) and NO workflows at all:",
            [
                *(f"  {t}" for t in own),
                'add [workflows."own-audits.yml"] to .github/canon.toml and run',
                "mise run fix:canon-files: the workflow it writes",
                "calls repo-own-audits.yml, which runs every audit:* task",
                "this repository defines, a job each (#704, #3305).",
            ],
        )
        return
    collector = re.compile(
        rf"({re.escape(canon)}/|\./)"
        r"\.github/workflows/repo-own-audits\.ya?ml"
    )
    if any(collector.match(ref) for flow in workflows for ref in flow.references):
        print(
            f"{NAME}: {len(own)} repo-defined audit task(s), collected by"
            " repo-own-audits.yml",
            flush=True,
        )
        return
    missing = "".join(f" {t}" for t in own if not runs(workflows, by_name(t)))
    if missing:
        findings.finding(
            "",
            f"repo-defined audit task(s) no workflow runs:{missing}",
            [
                'add [workflows."own-audits.yml"] to .github/canon.toml and run',
                "mise run fix:canon-files: the workflow it writes",
                (
                    "calls repo-own-audits.yml and runs every audit:* this repository"
                    " defines,"
                ),
                "or run each from a workflow here — or delete the task. A check",
                "nobody runs is a claim, not a check (#358 seam 1, #704).",
            ],
        )
        return
    print(
        f"{NAME}: {len(own)} repo-defined audit task(s), each run by a workflow here",
        flush=True,
    )


def main(argv: list[str]) -> int:
    """Run both halves over the tracked workflows.

    A canon that cannot be named, a workflow that cannot be read, or
    audit tasks that cannot be enumerated are their reader's refusal
    (belt/identity.py, `read`, belt/own_audits.py).

    Returns:
        0. A half that does not hold is a finding, which the launcher
        ends 1.

    """
    parser = argparse.ArgumentParser(
        prog="belt audit-scheduled", description=__doc__.splitlines()[0]
    )
    parser.parse_args(argv)
    names = selections.selected("workflows", root=Path.cwd())
    own = own_audits.tasks()
    canon = identity.repository() if own and names else None
    workflows = [read(Path(name)) for name in names]
    # The belt half applies where git tracks the belt (#2013).
    if tracked.has(BELT, root=Path.cwd()):
        belt_half(belt_starts(), workflows)
    if not own:
        print(f"{NAME}: this repository defines no audit:* of its own", flush=True)
    else:
        own_half(own, workflows, canon)
    return 0
