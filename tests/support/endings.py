"""How a function of the belt ended, for a row that takes either ending (#3652).

A property draws input the belt answers and input it refuses, so its one
call can end both ways. `ending` gives which: what the call returned, or
the refusals it ended in, a group's in the order raised. Any other
exception is the row's failure, which is what a property of any input
holds: the belt answers it, or refuses it by name.

    end = endings.ending(lambda: rust_api.population(document))
    assert end.returned or end.said == ["packages is not a list"]

It is for a function, whose answer is a value. A command's `main` answers
with a status and what it prints: that is tests/support/ended.py's.
"""

from typing import TYPE_CHECKING, NamedTuple

from belt import findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable


class Ending[T](NamedTuple):
    """What a call returned, None where it was refused; and its refusals."""

    returned: T | None
    refusals: list[findings.RefusedError]

    @property
    def said(self) -> list[str]:
        """Read each refusal's words, in the order raised."""
        return [str(refusal) for refusal in self.refusals]


def ending[T](call: Callable[[], T]) -> Ending[T]:
    """Make a call to its end.

    Returns:
        What it returned, or its refusals.

    """
    refusals: list[findings.RefusedError] = []
    returned = None
    try:
        returned = call()
    except* findings.RefusedError as group:
        refusals = list(launcher.leaves(group))
    return Ending(returned, refusals)
