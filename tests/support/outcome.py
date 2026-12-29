"""A call's answer, or the belt's refusal in its place, for a property.

A property of a reader holds one thing of what it answers and another of
what it refuses, and which it does is drawn:

    got = outcome(lambda: registry.token("o/r"))
    if isinstance(got, findings.RefusedError):
        assert ...

Return:
    assert ...

Any other exception leaves the call, and fails the property: no input
ends the belt in one (#3567).

"""

from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable


def outcome[T](call: Callable[[], T]) -> T | findings.RefusedError:
    """Make one call that may refuse.

    Returns:
        What it answered, or the refusal it raised.

    """
    try:
        return call()
    except findings.RefusedError as refused:
        return refused
