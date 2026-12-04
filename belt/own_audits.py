"""The `audit` task: run this repository's OWN audit:* tasks (#704).

    belt own-audits

`tasks()` is the one reader of "which audit:* tasks does THIS repository
define", as the canon identity has one reader (#579). Two callers need
the set: this command, which RUNS them, and `lint:audit-scheduled`
(belt/audit_scheduled.py), which proves something runs them. A fact
derived at two sites with no join is exactly the seam #358 named.

WHY NOT A WILDCARD. `ci` collects `lint:*` with mise's own glob, and
the obvious symmetry would be `depends = ["audit:*"]`. It does not work
here: the belt is delivered as mise's global config, so its own two
dozen audit tasks are visible to every consumer and a wildcard would
re-run the belt's legs a second time inside the leg that collected
them. A wildcard also drops `audit:web:links` silently, because mise's
`*` matches within ONE colon group.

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

FAILS CLOSED. Every failure is a finding and no list, never an empty
list, because an empty list is indistinguishable from "this repo
defines no audits", which is a green result. A check that cannot
enumerate says so (#568).

EVERY TASK RUNS, THEN THE FAILURES ARE REPORTED. Failing fast would let
one red task hide the rest; the belt's own legs do not hide each other,
because they are separate GitHub jobs. Exit 0 when every own task is
green or there is none, 1 on a red task or a refusal.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from belt import decoded, findings

NAME = "audit"
PREFIX = "audit:"
NO_BELT = (
    "ORG_BELT_DIR unset — no belt"
    " (CI: MISE_GLOBAL_CONFIG_FILE; local: lefthook run post-checkout)"
)


def belt_audits(config: Path) -> set[str] | None:
    """Name the audit tasks the belt config defines.

    Returns:
        The names; None after the finding when the config cannot be
        read, is not TOML, or defines none.

    """
    try:
        table = decoded.load_toml(config.read_bytes())
    except OSError:
        findings.finding(
            "",
            f"{config} missing — the belt's own task list is what",
            [
                "every other audit task is measured against; without it nothing can be",
                "called this repository's own",
            ],
        )
        return None
    except decoded.UndecodableError as err:
        findings.finding("", f"{config} is not TOML: {err}")
        return None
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
        findings.finding(
            "",
            f"no audit:* tasks found in {config} — the belt config is",
            [
                (
                    "unreadable or has changed shape; refusing to call every"
                    " audit task this"
                ),
                "repository's own",
            ],
        )
        return None
    return names


def listed() -> list[str] | None:
    """List every audit task mise defines here.

    Returns:
        The names; None after the finding when mise cannot list them.

    """
    done = subprocess.run(
        [shutil.which("mise") or "mise", "tasks", "ls", "--json"],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if done.returncode:
        findings.finding(
            "",
            "'mise tasks ls --json' failed — refusing to report an empty",
            ["audit set, which would read as 'this repository defines none'"],
        )
        return None
    try:
        entries = decoded.as_array(decoded.load_json(done.stdout), "mise tasks ls")
        names = [
            decoded.as_str(decoded.as_object(e, "a task").get("name"), "a task's name")
            for e in entries
        ]
    except decoded.UndecodableError as err:
        findings.finding("", "could not read the task list", [str(err)])
        return None
    return [n for n in names if n.startswith(PREFIX)]


def tasks() -> list[str] | None:
    """Name the audit tasks this repository defines, the belt's left out.

    Returns:
        The names, sorted, each once (none is an answer); None after the
        finding when they cannot be enumerated.

    """
    belt_dir = os.environ.get("ORG_BELT_DIR")
    if not belt_dir:
        findings.finding("", NO_BELT)
        return None
    belt = belt_audits(Path(belt_dir) / "config.toml")
    if belt is None:
        return None
    every = listed()
    if every is None:
        return None
    return sorted(set(every) - belt)


def run(task: str) -> bool:
    """Run one task.

    nested-mise: dispatching by name IS this command's job, and mise
    offers no other form of it: the names come from the CALLER's own
    config. The #82 race this marker answers for is a race with the
    PARALLEL lint fan-out: `audit` is collected by nothing (`ci`
    wildcards `lint:*`, and `depends = ["audit:*"]` is the shape this
    module exists to refuse), so this nesting never runs inside one.

    Returns:
        Whether it passed.

    """
    print(f"{NAME}: running {task}", flush=True)
    mise = shutil.which("mise") or "mise"
    return not subprocess.run([mise, "run", task], check=False).returncode


def main(argv: list[str]) -> int:
    """Run every audit task this repository defines.

    Returns:
        0 when each is green or there is none, 1 on a red task or when
        the tasks cannot be enumerated.

    """
    argparse.ArgumentParser(
        prog="belt own-audits",
        description="Run this repository's own audit:* tasks",
    ).parse_args(argv)
    own = tasks()
    if own is None:
        return 1
    if not own:
        print(f"{NAME}: no repo-defined audit:* tasks, skipped", flush=True)
        return 0
    failed = "".join(f" {t}" for t in own if not run(t))
    if failed:
        findings.finding("", f"repo-defined audit task(s) failed:{failed}")
        return 1
    print(f"{NAME}: {len(own)} repo-defined audit task(s), all green", flush=True)
    return 0
