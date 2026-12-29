"""What git says of its index, for a property that draws the tree (#3664).

The belt asks git which files it tracks through `tracked.tracked`,
`tracked.has` and `selections.selected`, each one `git ls-files`. A
property that draws a tree answers those here, starting no git, as one
program of `tests/support/answering.py`:

    def answer(call: Call) -> Answer:
        return git_index.answer(call, tree) if call.program == "git" else ...

A pathspec means what git's default one does: `*` crosses a slash, one
with no wildcard names a file or everything under a directory, and `:!`
or `:(exclude,glob)` before one leaves its files out.
"""

import fnmatch
import os
from typing import TYPE_CHECKING

import pytest

from tests.support.answering import Answer

if TYPE_CHECKING:
    from collections.abc import Collection

    from tests.support.answering import Call

EXCLUDES = (":!", ":(exclude,glob)")


def matches(path: str, pathspec: str) -> bool:
    """Say whether one pathspec, with no exclusion before it, names a path.

    Returns:
        True when it does.

    """
    if any(char in pathspec for char in "*?["):
        return fnmatch.fnmatchcase(path, pathspec)
    return path == pathspec or path.startswith(f"{pathspec.rstrip('/')}/")


def listed(tree: Collection[str], pathspecs: Collection[str]) -> list[str]:
    """List the files of a tree that git's pathspecs name.

    Returns:
        The paths in git's order, by their bytes; the whole tree where no
        pathspec includes any.

    """
    included = [spec for spec in pathspecs if not spec.startswith(EXCLUDES)]
    excluded = [
        spec.removeprefix(prefix)
        for prefix in EXCLUDES
        for spec in pathspecs
        if spec.startswith(prefix)
    ]
    return sorted(
        (
            path
            for path in tree
            if (not included or any(matches(path, spec) for spec in included))
            and not any(matches(path, spec) for spec in excluded)
        ),
        key=os.fsencode,
    )


def answer(call: Call, tree: Collection[str]) -> Answer:
    """Answer one `git ls-files` over the tree.

    Returns:
        The listing, or the yes or no. Any other command is the row's
        mistake.

    """
    match call.argv:
        case ["git", "ls-files", "--error-unmatch", "--", path]:
            return Answer(status=0 if path in tree else 1)
        case ["git", "ls-files", "-z", "--", *pathspecs]:
            paths = listed(tree, pathspecs)
            return Answer(out=b"".join(os.fsencode(path) + b"\0" for path in paths))
        case _:
            pytest.fail(f"git is asked something else: {call.argv}")
