"""lint:audit-scheduled: every audit:* task has a workflow that runs it.

A check nobody runs is a claim, not a check (#358 seam 1). The task's
comment in mise/config.toml has the history and the two halves' reasons
(#704, #1355, #1858); this is its logic (#1911).

Half 1, the BELT's audit tasks, only where the belt's config is
(mise/config.toml in the working directory): each `[tasks."audit:<n>"]`
header names a task, and each must appear as `mise run audit:<n>` in a
workflow. Zero headers is red: the enumeration is broken.

Half 2, this repository's OWN audit tasks (belt/own_audits.py's
`tasks`, read in process), everywhere: none is the ordinary answer;
with no workflow at all they are red; otherwise a workflow that calls
the canon's repo-own-audits.yml collects them all, or each must appear
as `mise run <task>` in a workflow.

The workflows searched are the tracked files of belt/selections.py's
`workflows`, read in process (#2706): GitHub runs a workflow only from
those, so nothing else in the directory schedules a task. A name
matches when no `[a-z-]` follows it, so `audit:fuzz` is not
`audit:fuzz-long`.

Usage:
  belt audit-scheduled

The canon's OWNER/REPO (security/identity.toml, `identity.field`) is
read when there are own tasks and workflows. Each file is read as UTF-8,
strictly. Exit 0 with each half's line, 1 on a finding or when the own
tasks or the canon cannot be read, 2 on a read error. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, identity, own_audits, selections, tracked

EXIT_RED = 1
EXIT_ERROR = 2
CONFIG = Path("mise/config.toml")
AUDIT = re.compile(r'^\[tasks\."audit:([a-z-]+)"\]')
NAME = "lint:audit-scheduled"


def read(path: Path) -> list[str]:
    """Read a file as UTF-8, strictly.

    Returns:
        Its lines, a CRLF or a lone CR read as a newline.

    Raises:
        findings.RefusedError: it cannot be read or is not UTF-8, the
            file its subject, ending EXIT_ERROR.

    """
    try:
        return decoded.load_text(path.read_bytes()).split("\n")
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(
            str(err), subject=str(path), status=EXIT_ERROR
        ) from err


def runs(lines: list[str], task: str) -> bool:
    """Say whether a workflow line runs a task.

    Returns:
        True when some line holds `mise run <task>` with no `[a-z-]` after.

    """
    run = re.compile(rf"mise run {re.escape(task)}([^a-z-]|$)")
    return any(run.search(line) for line in lines)


def belt_half(config: list[str], lines: list[str]) -> int:
    """Hold the belt's audit tasks, `config`'s lines, to a scheduling workflow.

    Returns:
        0 when every one is run, EXIT_RED otherwise.

    """
    audits = [match.group(1) for line in config if (match := AUDIT.match(line))]
    if not audits:
        findings.finding("", "zero belt audit tasks enumerated — the grep is broken")
        return EXIT_RED
    bad = "".join(f" audit:{t}" for t in audits if not runs(lines, f"audit:{t}"))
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
        return EXIT_RED
    print(f"{NAME}: {len(audits)} belt audit task(s), every one scheduled", flush=True)
    return 0


def own_half(own: list[str], lines: list[str], canon: str | None) -> int:
    """Hold this repository's own audit tasks to a workflow.

    `canon` is the canon's OWNER/REPO, None when no workflow is named:
    the canon is read only when there is a workflow to search.

    Returns:
        0 when every one is run or collected, EXIT_RED otherwise.

    """
    if canon is None:
        findings.finding(
            "",
            "repo-defined audit task(s) and NO workflows at all:",
            [
                *(f"  {t}" for t in own),
                "wire the own-audits stub (workflow-templates/own-audits.yml) —",
                "it calls repo-own-audits.yml, whose one leg runs every audit:*",
                "this repository defines (#704, #1858).",
            ],
        )
        return EXIT_RED
    collector = re.compile(
        rf"uses:[ \t\r\f\v]*({re.escape(canon)}/|\./)"
        r"\.github/workflows/repo-own-audits\.ya?ml"
    )
    if any(collector.search(line) for line in lines):
        print(
            f"{NAME}: {len(own)} repo-defined audit task(s), collected by"
            " repo-own-audits.yml",
            flush=True,
        )
        return 0
    missing = "".join(f" {t}" for t in own if not runs(lines, t))
    if missing:
        findings.finding(
            "",
            f"repo-defined audit task(s) no workflow runs:{missing}",
            [
                "wire the own-audits stub (workflow-templates/own-audits.yml), which",
                (
                    "calls repo-own-audits.yml and runs every audit:* this repository"
                    " defines,"
                ),
                "or run each from a workflow here — or delete the task. A check",
                "nobody runs is a claim, not a check (#358 seam 1, #704).",
            ],
        )
        return EXIT_RED
    print(
        f"{NAME}: {len(own)} repo-defined audit task(s), each run by a workflow here",
        flush=True,
    )
    return 0


def canon_of() -> str:
    """Name the canon, as the identity declaration states it.

    Returns:
        OWNER/REPO.

    Raises:
        findings.RefusedError: the declaration cannot name it.

    """
    try:
        return f"{identity.field('owner')}/{identity.field('repo')}"
    except identity.IdentityError as err:
        raise findings.RefusedError(str(err)) from err


def main(argv: list[str]) -> int:
    """Run both halves over the tracked workflows.

    A canon that cannot be named, or a file that cannot be read, is
    its reader's refusal (`canon_of`, `read`).

    Returns:
        0 when both hold; EXIT_RED when one does not, or when the own
        tasks cannot be read.

    """
    parser = argparse.ArgumentParser(prog="belt audit-scheduled")
    parser.parse_args(argv)
    workflows = selections.selected("workflows", root=Path.cwd())
    own = own_audits.tasks()
    if own is None:
        return EXIT_RED
    canon = canon_of() if own and workflows else None
    lines = [line for name in workflows for line in read(Path(name))]
    status = 0
    # The belt half applies where git tracks a belt config (#2013).
    if tracked.has(str(CONFIG), root=Path.cwd()):
        status = belt_half(read(CONFIG), lines)
    if not own:
        print(f"{NAME}: this repository defines no audit:* of its own", flush=True)
        return status
    return own_half(own, lines, canon) or status
