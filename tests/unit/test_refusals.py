"""tests/support/refusals.py: a refusal is a value, a traceback is not (#3663)."""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings
from tests.support.refusals import Refused, outcome

if TYPE_CHECKING:
    from collections.abc import Callable


def raising(error: Exception) -> Callable[[], int]:
    """Make a call that ends in this error.

    Returns:
        The call.

    """

    def call() -> int:
        raise error

    return call


def test_a_value_is_itself() -> None:
    """What the call returned, None among it."""
    assert outcome(lambda: 3) == 3
    assert outcome(lambda: None) is None


def test_one_refusal_and_a_group_are_refused_alike() -> None:
    """Each refusal's words and subject, a kind of refusal among them."""
    one = findings.RefusedError("no a", subject="a")
    two = decoded.UndecodableError("no b", subject="b")
    alone = outcome(raising(two))
    both = outcome(raising(ExceptionGroup("two", [one, two])))
    assert isinstance(alone, Refused)
    assert isinstance(both, Refused)
    assert (alone.lines, alone.subjects) == (["no b"], {"b"})
    assert (both.lines, both.subjects) == (["no a", "no b"], {"a", "b"})


def test_any_other_error_is_raised_as_it_came() -> None:
    """Alone, and in a group beside a refusal."""
    with pytest.raises(KeyError):
        outcome(raising(KeyError("k")))
    mixed = ExceptionGroup("two", [findings.RefusedError("a"), KeyError("k")])
    with pytest.raises(ExceptionGroup) as raised:
        outcome(raising(mixed))
    assert raised.value is mixed
