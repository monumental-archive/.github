"""A command's skip line, the one way every command says it (#2706).

A belt command that does not apply to the tree it runs in (no file of
its kind tracked, no configuration adopted) ends 0 and says why, in
its task's own words:

    return skipped("no SQL tracked")      # lint:sql: no SQL tracked, skipped

The task's name is `findings.task_name()`, the one the finding writer
names, so a skip and a finding of one task begin alike.
"""

from belt import findings


def skipped(why: str) -> int:
    """Say the command does not apply, and why.

    Returns:
        0: a skip is clean.

    """
    print(f"{findings.task_name()}: {why}, skipped")
    return 0
