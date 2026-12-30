"""A command's skip line, the one way every command says it (#2706).

A belt command that does not apply to the tree it runs in (no file of
its kind tracked, no configuration adopted) ends 0 and says why, in
its task's own words:

    return skipped("no SQL tracked")      # lint:sql: no SQL tracked, skipped

The task's name is `findings.task_name()`, the one the finding writer
names, so a skip and a finding of one task begin alike. A skip that is
one leg's of the command, or one subject's, names it as a finding does,
between the task and the reason (#2887):

    return skipped("no .gomuignore tracked", subject="go")
    # audit:mutants: go: no .gomuignore tracked, skipped

A command's first step is one function that returns what the command
works on, or a `Skip` holding the reason (#2885), so what asks whether
the command would skip here (belt/audit_legs.py, belt/gate_shard.py,
belt/testing_adoption.py) calls the command's own function and never
keeps a copy of its condition:

    found = locks()
    if isinstance(found, Skip):
        return skipped(found.why)

A first step starts no tool but git: the first two of those callers run
before any toolchain is installed.

The line is flushed as it is printed, as every line a command prints is
(#1872): a command can say more after a skip (fix:badges' halves).
"""

from dataclasses import dataclass

from belt import findings, workflow_command


@dataclass(frozen=True)
class Skip:
    """A command's first step found nothing to work on, and why."""

    why: str


def skipped(why: str, subject: str = "") -> int:
    """Say the command, or the `subject` of it given, does not apply, and why.

    Returns:
        0: a skip is clean.

    """
    said = f"{subject}: {why}" if subject else why
    workflow_command.say(f"{findings.task_name()}: {said}, skipped")
    return 0
