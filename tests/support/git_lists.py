"""What `git ls-files` prints, for a property that stands in for git (#3704).

A property whose tree is small plants it (`trees.standing`) and asks the
real git. One whose tree is made up in memory answers for git instead, and
this is the one place that says how git's listing is written, for each way
belt/tracked.py asks for it:

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return git_lists.listed(call, ["go.mod"])

`listed` is given the names git holds that the pathspecs of the call match.
`holds` answers for the one name `tracked.has` asks for.
"""

import os
from typing import TYPE_CHECKING

from tests.support.answering import Answer

if TYPE_CHECKING:
    from collections.abc import Iterable

    from tests.support.answering import Call

# The id of the empty blob, for a listing that gives each entry's.
BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
# A git that cannot answer.
FAILED = Answer(128, err=b"fatal: no")


def listed(call: Call, names: Iterable[str]) -> Answer:
    """Answer an `ls-files` that `names` of the index match, in their order.

    Asked for one name as itself, it lists that name alone.

    Returns:
        Each name, after its mode, id and stage where the call asks for them.

    """
    if "--literal-pathspecs" in call.argv:
        names = [name for name in names if name == call.argv[-1]]
    entry = f"100644 {BLOB} 0\t" if "-s" in call.argv else ""
    return Answer(out=os.fsencode("".join(f"{entry}{name}\0" for name in names)))


def holds(call: Call, *, tracked: bool | None) -> Answer:
    """Answer whether git tracks the one name the call asks for.

    Returns:
        The name listed, or nothing; for None, a git that fails.

    """
    if tracked is None:
        return FAILED
    return listed(call, call.argv[-1:] if tracked else [])
