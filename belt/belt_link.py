"""lint:belt-link: nothing is tracked under .config/mise/ but the canon's statement.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). The org hooks link a clone to the belt its gate stub pins
(#1686) under `.config/mise/`, and that link and its lock are the
machine's, never the repository's: a repository's own config is
`mise.toml` at its root. The one file allowed there is the canon's own
statement of its belt, `.config/mise/conf.d/belt-dir.toml` (#2190),
and only in the canon, the tree that tracks `mise/config.toml`.

Usage:
  belt belt-link

Exit 0 with one line when nothing else is tracked there; 1 with the
finding naming each file that is.
"""

import argparse

from belt import findings
from belt.tracked import has, tracked

NAME = "lint:belt-link"
LINK = ".config/mise/"
# The canon's statement of its own belt, and what makes a tree the canon.
OWN = ".config/mise/conf.d/belt-dir.toml"
BELT = "mise/config.toml"


def main(argv: list[str]) -> int:
    """Refuse a file tracked where the belt's link lives.

    Returns:
        0 when none is; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: one is, each named.

    """
    argparse.ArgumentParser(
        prog="belt belt-link", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    listed = tracked(LINK)
    stray = [path for path in listed if path != OWN or not has(BELT)]
    if stray:
        raise findings.RefusedError(
            "the belt's link and lock live in .config/mise/; a repository's",
            ["own config is mise.toml at its root. Tracked there:", *stray],
        )
    allowed = f" but the canon's statement, {OWN}" if listed else ""
    print(f"{NAME}: nothing tracked under {LINK}{allowed}")
    return 0
