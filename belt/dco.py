"""lint:dco: every commit carries a sign-off matching its author.

OSPS-LE-01.01: contributors assert legal authorisation for their
contributions with a Developer Certificate of Origin sign-off. The
task's file has the rule; this is its logic
(#2191).

The commits judged are the ones the commit lints read: those of the
change's head (queue_head.py's `head`) that are ahead of its base:
`--base`, the commit the gate's run names (#3546), else `origin/main`.
On a pull request's run the head is the merge's second parent;
everywhere else it is HEAD. So the merge GitHub minted is not judged,
and a merge the developer made is. A commit is signed off when one of
its `Signed-off-by:` trailers (any case) carries `<author email>`,
matched as fixed text: a real address holds regex metacharacters (the +
in a GitHub noreply address), and a pattern would match the wrong
person. Every trailer is read to the end (#1637).

With `--base` there is no skip: a base the checkout does not hold is
refused. Without it, no `origin/main` is a skip, said by name. A git that
cannot say whether there is one is no such answer: it ends the lint in its
own words (`tracked.GitUnanswerableError`).

Usage:
  belt dco [--base <sha>]             (in the repository, from its root)

Exit 0 with one line, 1 with the finding naming each unsigned commit.
"""

import argparse
import os

from belt import findings, queue_head, tracked, workflow_command
from belt.skipped import skipped

BASE = "origin/main"
NAME = "lint:dco"
TRAILER = "signed-off-by:"
SHORT = 8


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    base: str | None


def signed_off(sha: str) -> bool:
    """Ask whether a commit's sign-off names its author's address.

    Returns:
        True when a `Signed-off-by:` line carries `<author email>`.

    """
    said = tracked.answer(f"read {sha}", ["log", "-1", "--format=%ae%n%B", sha])
    email, _, body = os.fsdecode(said).partition("\n")
    return any(
        line.lower().startswith(TRAILER) and f"<{email}>" in line
        for line in body.split("\n")
    )


def main(argv: list[str]) -> int:
    """Judge every commit ahead of the base.

    Returns:
        0: all signed off, or skipped. 1: one or more are not.

    Raises:
        findings.RefusedError: the base given is not in the checkout.

    """
    parser = argparse.ArgumentParser(
        prog="belt dco", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--base",
        metavar="SHA",
        help="the commit the change is measured from, in place of origin/main",
    )
    base = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    ).base
    if base is None:
        if not tracked.ref(tracked.ORIGIN_MAIN):
            return skipped(f"no {BASE}")
        base = BASE
    elif tracked.commit(base) is None:
        raise findings.RefusedError(
            f"the base {base!r} is not in the checkout, so no commit was judged"
        )
    ahead = ["rev-list", f"{base}..{queue_head.head()}"]
    listed = tracked.answer(f"list the commits ahead of {base}", ahead)
    shas = os.fsdecode(listed).split()
    bad = [sha[:SHORT] for sha in shas if not signed_off(sha)]
    if bad:
        findings.finding(
            "",
            f"commits missing a sign-off matching their author: {' '.join(bad)}",
            ["fix with: git commit -s   (or: git rebase --signoff origin/main)"],
        )
        return 1
    workflow_command.say(f"{NAME}: {len(shas)} commits signed off")
    return 0
