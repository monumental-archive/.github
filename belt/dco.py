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

`ahead` is the one reader of those commits, and lint:agreement's too
(belt/agreement.py, #3906).

With `--base` there is no skip: a base the checkout does not hold is
refused. Without it, no `origin/main` is a skip, said by name. A git that
cannot say whether there is one is no such answer: it ends the lint in its
own words (`tracked.GitUnanswerableError`).

Usage:
  belt dco [--base <sha>]             (in the repository, from its root)

Exit 0 with one line, 1 with the finding naming each unsigned commit.
"""

import argparse
from typing import NamedTuple

from belt import findings, queue_head, tracked, workflow_command
from belt.skipped import skipped

BASE = "origin/main"
NAME = "lint:dco"
TRAILER = "signed-off-by:"
SHORT = 8


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    base: str | None


class Commit(NamedTuple):
    """One commit of a change, as its author wrote it."""

    sha: str
    parents: list[str]
    email: str
    message: str


def ahead(base: str) -> list[Commit]:
    """Read the commits of the change's head that are ahead of its base.

    Returns:
        Each one, newest first.

    """
    listed = tracked.answer(
        f"list the commits ahead of {base}",
        [
            *("rev-list", "--no-commit-header", "--format=%x00%H%n%P%n%ae%n%B"),
            f"{base}..{queue_head.head()}",
        ],
    )
    commits: list[Commit] = []
    for said in tracked.split(listed):
        sha, parents, email, message = said.split("\n", 3)
        commits.append(Commit(sha, parents.split(), email, message))
    return commits


def signed_off(commit: Commit) -> bool:
    """Ask whether a commit's sign-off names its author's address.

    Returns:
        True when a `Signed-off-by:` line carries `<author email>`.

    """
    return any(
        line.lower().startswith(TRAILER) and f"<{commit.email}>" in line
        for line in commit.message.split("\n")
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
    commits = ahead(base)
    bad = [commit.sha[:SHORT] for commit in commits if not signed_off(commit)]
    if bad:
        findings.finding(
            "",
            f"commits missing a sign-off matching their author: {' '.join(bad)}",
            ["fix with: git commit -s   (or: git rebase --signoff origin/main)"],
        )
        return 1
    workflow_command.say(f"{NAME}: {len(commits)} commits signed off")
    return 0
