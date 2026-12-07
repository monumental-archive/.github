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

The workflows searched are the files named, exactly: GitHub runs a
workflow only from those, so nothing else in the directory schedules a
task. A name matches when no `[a-z-]` follows it, so `audit:fuzz` is not
`audit:fuzz-long`.

Usage:
  belt audit-scheduled [WORKFLOW...]

The canon's OWNER/REPO (security/identity.toml, `identity.field`) is
read when there are own tasks and workflows. Each file is read as UTF-8,
strictly. Exit 0 with each half's line, 1 on a finding or when the own
tasks or the canon cannot be read, 2 on a read error. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, identity, own_audits, tracked

EXIT_RED = 1
EXIT_ERROR = 2
CONFIG = Path("mise/config.toml")
AUDIT = re.compile(r'^\[tasks\."audit:([a-z-]+)"\]')
NAME = "lint:audit-scheduled"


class Args(argparse.Namespace):
    """The command line, typed."""

    workflows: list[str]


def read(path: Path) -> list[str] | None:
    """Read a file as UTF-8, strictly.

    Returns:
        Its lines, a CRLF or a lone CR read as a newline; None after the finding
        when it cannot be read or is not UTF-8.

    """
    try:
        return decoded.load_text(path.read_bytes()).split("\n")
    except (OSError, decoded.UndecodableError) as err:
        findings.finding("", f"{path}: {err}")
        return None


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


def canon_of() -> str | None:
    """Name the canon, as the identity declaration states it.

    Returns:
        OWNER/REPO; None after the finding when it cannot be read.

    """
    try:
        return f"{identity.field('owner')}/{identity.field('repo')}"
    except identity.IdentityError as err:
        findings.finding("", str(err))
        return None


def main(argv: list[str]) -> int:
    """Run both halves over the workflows named.

    Returns:
        0 when both hold; EXIT_RED when one does not, or when the own
        tasks or the canon cannot be read; EXIT_ERROR on a read error.

    """
    parser = argparse.ArgumentParser(prog="belt audit-scheduled")
    parser.add_argument("workflows", nargs="*")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    own = own_audits.tasks()
    if own is None:
        return EXIT_RED
    canon: str | None = None
    if own and args.workflows:
        canon = canon_of()
        if canon is None:
            return EXIT_RED
    lines: list[str] = []
    for name in args.workflows:
        workflow = read(Path(name))
        if workflow is None:
            return EXIT_ERROR
        lines += workflow
    status = 0
    # The belt half applies where git tracks a belt config (#2013).
    if tracked.has(str(CONFIG), root=Path.cwd()):
        config = read(CONFIG)
        if config is None:
            return EXIT_ERROR
        status = belt_half(config, lines)
    if not own:
        print(f"{NAME}: this repository defines no audit:* of its own", flush=True)
        return status
    return own_half(own, lines, canon) or status
