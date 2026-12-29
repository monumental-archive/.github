"""What a function of the belt gives, a refusal as much as an answer (#3659).

A property judges both beside what it drew, so the refusal comes back as a
value, never through an `except` that holds assertions:

    found = outcome(lambda: commit_scopes.declared(listed))
    if isinstance(found, findings.RefusedError):
        assert str(found) == ...

Any other exception leaves the call, and fails the property.
"""

from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable


def outcome[T](call: Callable[[], T]) -> T | findings.RefusedError:
    """Call a function of the belt.

    Returns:
        What it returned, or the refusal it raised.

    """
    try:
        return call()
    except findings.RefusedError as refused:
        return refused
