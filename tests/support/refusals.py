"""What a call was refused with, as a value (#3661).

A property that draws any input asks for an answer or the belt's refusal,
and judges whichever it is. `pytest.raises` is for a row that knows which.
"""

from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def outcome[T](ask: Callable[[], T]) -> T | findings.RefusedError:
    """Ask for what may be refused.

    Any other exception is the caller's, a traceback in a property.

    Returns:
        The answer, or the refusal.

    """
    try:
        return ask()
    except findings.RefusedError as refused:
        return refused


def words(ask: Callable[[], object]) -> list[str]:
    """Ask for what may be refused at once, by one refusal or a group.

    Returns:
        The words of each refusal, in order; none where it answered.

    """
    found: list[str] = []
    try:
        ask()
    except* findings.RefusedError as group:
        found = [*_each(group)]
    return found


def _each(group: BaseExceptionGroup[findings.RefusedError]) -> Iterator[str]:
    """Read the refusals of a group, at any depth.

    Yields:
        Each one's words.

    """
    for one in group.exceptions:
        if isinstance(one, BaseExceptionGroup):
            yield from _each(one)
        else:
            yield str(one)
