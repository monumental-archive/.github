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

The line is flushed as it is printed, as every line a command prints is
(#1872): a command can say more after a skip (fix:badges' halves).
"""

from belt import findings


def skipped(why: str, subject: str = "") -> int:
    """Say the command, or the `subject` of it given, does not apply, and why.

    Returns:
        0: a skip is clean.

    """
    said = f"{subject}: {why}" if subject else why
    print(f"{findings.task_name()}: {said}, skipped", flush=True)
    return 0
