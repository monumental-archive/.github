"""What a function of the belt gives, a refusal as much as an answer (#3718).

A property draws any input, so it asks for an answer or the belt's refusal
and judges whichever it is, beside what it drew:

    found = outcome(lambda: commit_scopes.declared(listed))
    if isinstance(found, findings.RefusedError):
        assert str(found) == ...

`words` is for a call that refuses several things at once: the words of each
refusal, one or a group. Any other exception leaves either, and fails the
property. `pytest.raises` is for a row that knows which it is.
"""

from typing import TYPE_CHECKING

from belt import findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable


def outcome[T](call: Callable[[], T]) -> T | findings.RefusedError:
    """Call a function that may refuse.

    Returns:
        What it returned, or the refusal it raised.

    """
    try:
        return call()
    except findings.RefusedError as refused:
        return refused


def words(call: Callable[[], object]) -> list[str]:
    """Call a function that may refuse several things at once.

    Returns:
        The words of each refusal, in the order raised; none where it
        returned.

    """
    found: list[str] = []
    try:
        call()
    except* findings.RefusedError as group:
        found = [str(refused) for refused in launcher.leaves(group)]
    return found
