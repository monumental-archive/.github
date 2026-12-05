"""lint:dco: every commit carries a sign-off matching its author.

OSPS-LE-01.01: contributors assert legal authorisation for their
contributions with a Developer Certificate of Origin sign-off. The
task's comment in mise/config.toml has the rule; this is its logic
(#2191).

The commits judged are the ones the commit lints read: those ahead of
`origin/main`, and for a pull request's synthetic merge its second
parent's, so the merge GitHub minted is not judged. A commit is signed
off when one of its `Signed-off-by:` trailers (any case) carries
`<author email>`, matched as fixed text: a real address holds regex
metacharacters (the + in a GitHub noreply address), and a pattern
would match the wrong person. Every trailer is read to the end (#1637).

No `origin/main` is a skip, said by name.

Usage:
  belt dco                            (in the repository, from its root)

Exit 0 with one line, 1 with the finding naming each unsigned commit.
"""

import argparse
import shutil
import subprocess

from belt import findings

GIT = shutil.which("git") or "git"
BASE = "origin/main"
NAME = "lint:dco"
TRAILER = "signed-off-by:"
# A merge commit's parents line: the commit, then its two parents.
MERGE_WORDS = 3
SHORT = 8


def git(*args: str) -> str:
    """Run git in the working directory.

    Returns:
        git's standard output.

    """
    return subprocess.run(
        [GIT, *args], capture_output=True, text=True, check=True
    ).stdout


def tip() -> str:
    """Name the branch's head: HEAD, or a merge commit's second parent.

    Returns:
        A revision naming the branch's own commits.

    """
    parents = git("rev-list", "--parents", "-n", "1", "HEAD").split()
    return "HEAD^2" if len(parents) >= MERGE_WORDS else "HEAD"


def signed_off(sha: str) -> bool:
    """Ask whether a commit's sign-off names its author's address.

    Returns:
        True when a `Signed-off-by:` line carries `<author email>`.

    """
    email, _, body = git("log", "-1", "--format=%ae%n%B", sha).partition("\n")
    return any(
        line.lower().startswith(TRAILER) and f"<{email}>" in line
        for line in body.split("\n")
    )


def main(argv: list[str]) -> int:
    """Judge every commit ahead of origin/main.

    Returns:
        0: all signed off, or skipped. 1: one or more are not.

    """
    argparse.ArgumentParser(
        prog="belt dco", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    known = subprocess.run(
        [GIT, "rev-parse", "--verify", BASE],
        capture_output=True,
        check=False,  # pragma: no mutate -- a None or absent check is False too
    )
    if known.returncode != 0:
        print(f"{NAME}: no {BASE}, skipped")
        return 0
    shas = git("rev-list", f"{BASE}..{tip()}").split()
    bad = [sha[:SHORT] for sha in shas if not signed_off(sha)]
    if bad:
        findings.finding(
            "",
            f"commits missing a sign-off matching their author: {' '.join(bad)}",
            ["fix with: git commit -s   (or: git rebase --signoff origin/main)"],
        )
        return 1
    print(f"{NAME}: {len(shas)} commits signed off")
    return 0
