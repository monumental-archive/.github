"""A call that may refuse, ended as a value a property can judge (#3663).

A property judges what a function returns and what it refuses in one
place, so it takes either as a value:

    got = outcome(lambda: shard_runner.vitest_files(listing))
    if isinstance(got, Refused):
        ...                         # got.lines, got.subjects
        return
    ...                             # what the function returned

The belt refuses with a `findings.RefusedError`, or with a group of them,
one for each defect. Both are a `Refused` here. Every other exception, and
a group that holds one, is raised as it came: it is the defect a property
looks for. A whole command, its streams and its status, is
tests/support/ended.py's.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class Refused:
    """What a call refused: each refusal, in the order it was raised."""

    refusals: list[findings.RefusedError]

    @property
    def lines(self) -> list[str]:
        """Read each refusal's words."""
        return [str(each) for each in self.refusals]

    @property
    def subjects(self) -> set[str]:
        """Read what the refusals concern."""
        return {each.subject for each in self.refusals}


def outcome[T](call: Callable[[], T]) -> T | Refused:
    """Make a call that may refuse.

    Returns:
        What it returned, or what it refused.

    """
    try:
        return call()
    except findings.RefusedError as refused:
        return Refused([refused])
    except ExceptionGroup as group:
        refusals = [e for e in group.exceptions if isinstance(e, findings.RefusedError)]
        if len(refusals) < len(group.exceptions):
            raise
        return Refused(refusals)
